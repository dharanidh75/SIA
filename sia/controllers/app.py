"""Application factory: wiring only.

Nothing here decides anything. The factory builds the engine, applies
migrations, optionally seeds the starter curriculum, constructs the services and
mounts the controllers.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from sia import __version__
from sia.config import Settings
from sia.controllers.access import authenticate
from sia.controllers.deps import Services
from sia.controllers.learner_controller import router as learner_router
from sia.controllers.practice_controller import router as practice_router
from sia.controllers.progress_controller import router as progress_router
from sia.controllers.roadmap_controller import router as roadmap_router
from sia.controllers.tutor_controller import router as tutor_router
from sia.controllers.ui_controller import router as ui_router
from sia.db.migrate import apply_migrations
from sia.db.seed import seed
from sia.db.session import build_engine, build_session_factory, ensure_parent_dir
from sia.services.application import LearningService, RoadmapService
from sia.services.companion import CompanionService
from sia.services.llm import (
    build_demo_renderer,
    build_grader,
    build_roadmap_planner,
    build_tutor,
)
from sia.services.mastery import EwmaMasteryModel
from sia.services.news import build_news
from sia.services.planner import AdaptivePlanner
from sia.services.scheduling import MasteryIntervalScheduler
from sia.services.teaching import TeachingPolicy
from sia.services.tutoring import TutoringService

UI_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
]


def build_services(settings: Settings) -> Services:
    mastery_model = EwmaMasteryModel()
    scheduler = MasteryIntervalScheduler()
    planner = AdaptivePlanner(
        prerequisite_threshold=settings.prerequisite_threshold,
        mastery_threshold=settings.mastery_threshold,
    )
    tutor = build_tutor(
        settings.tutor_backend, api_key=settings.groq_api_key, model=settings.groq_model
    )
    roadmap_planner = build_roadmap_planner(
        settings.tutor_backend, api_key=settings.groq_api_key, model=settings.groq_model
    )
    demo = build_demo_renderer(
        settings.tutor_backend, api_key=settings.groq_api_key, model=settings.groq_model
    )
    grader = build_grader(
        settings.grader_backend,
        api_key=settings.groq_api_key,
        model=settings.groq_model,
    )
    policy = TeachingPolicy()
    news = build_news(settings.news_backend, timeout=settings.news_timeout)
    learning = LearningService(
        mastery_model=mastery_model,
        scheduler=scheduler,
        planner=planner,
        mastery_threshold=settings.mastery_threshold,
        prerequisite_threshold=settings.prerequisite_threshold,
    )
    roadmaps = RoadmapService(roadmap_planner)
    tutoring = TutoringService(tutor=tutor, grader=grader, policy=policy)
    return Services(
        mastery_model=mastery_model,
        scheduler=scheduler,
        planner=planner,
        tutor=tutor,
        grader=grader,
        roadmap_planner=roadmap_planner,
        policy=policy,
        learning=learning,
        roadmaps=roadmaps,
        tutoring=tutoring,
        companion=CompanionService(
            learning=learning,
            roadmaps=roadmaps,
            tutoring=tutoring,
            demo=demo,
            news=news,
            mastery_threshold=settings.mastery_threshold,
        ),
    )


def default_ui_dir() -> Path:
    """``frontend/dist`` next to the package, when the React app has been built."""
    return Path(__file__).resolve().parents[2] / "frontend" / "dist"


def create_app(
    settings: Optional[Settings] = None,
    session_factory: Optional[sessionmaker[Session]] = None,
    *,
    seed_curriculum: bool = True,
    serve_ui: bool = True,
) -> FastAPI:
    settings = settings or Settings.from_env()

    if settings.auth_mode == "local":
        if not settings.database_url.startswith("sqlite:///"):
            raise ValueError("Offline mode requires SQLite")
    elif (
        settings.auth_mode != "supabase"
        or not settings.supabase_url.startswith("https://")
        or not settings.publishable_key.startswith("sb_publishable_")
    ):
        raise ValueError(
            "Configure Supabase HTTPS URL and publishable key or explicitly select local mode"
        )
    if session_factory is None:
        ensure_parent_dir(settings.database_url)
        if settings.auto_migrate:
            apply_migrations(settings.database_url)
        session_factory = build_session_factory(build_engine(settings.database_url))

    if seed_curriculum and settings.auto_migrate:
        with session_factory() as session:
            seed(session)

    app = FastAPI(
        title="SIA",
        version=__version__,
        description=(
            "Self-improving learning loop: attempts update mastery, mastery drives "
            "the review schedule, the schedule decides what is served next, and "
            "every explanation records the teaching approach it used so feedback "
            "scores the approach as well as the concept. The React app in "
            "frontend/ talks to the /session, /chat, /roadmap, /attempt, /news "
            "and /demo endpoints."
        ),
    )
    from sia.controllers.access import RequestBudget

    app.state.budget = RequestBudget()
    app.state.settings = settings
    app.state.session_factory = session_factory
    app.state.services = build_services(settings)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=UI_ORIGINS,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(RequestValidationError)
    def invalid_input(_request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {"loc": e["loc"], "type": e["type"], "msg": "Invalid field"}
            for e in exc.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": errors})

    @app.exception_handler(LookupError)
    def _not_found(_request: Request, exc: LookupError) -> JSONResponse:
        return JSONResponse(
            status_code=404, content={"detail": "Requested resource unavailable"}
        )

    @app.get("/auth/config")
    def auth_config():
        if settings.auth_mode == "local":
            return {"mode": "local"}
        return {
            "mode": "supabase",
            "url": settings.supabase_url,
            "key": settings.publishable_key,
        }

    @app.exception_handler(IntegrityError)
    def conflict(request: Request, exc: IntegrityError):
        return JSONResponse(status_code=409, content={"detail": "Conflicting write"})

    @app.middleware("http")
    async def protect(request: Request, call_next):
        if settings.auth_mode == "local" and request.headers.get("origin") not in (
            None,
            *UI_ORIGINS,
            str(request.base_url).rstrip("/"),
        ):
            return JSONResponse(
                status_code=403, content={"detail": "Local origin required"}
            )
        response = await call_next(request)
        if settings.auth_mode == "supabase" and request.method == "POST":
            import logging

            route = getattr(request.scope.get("route"), "path", "unknown")
            logging.getLogger(__name__).info(
                "request route=%s status=%s", route, response.status_code
            )
        response.headers["Cache-Control"] = "no-store"
        return response

    for router in (
        learner_router,
        roadmap_router,
        practice_router,
        progress_router,
        tutor_router,
        ui_router,
    ):
        app.include_router(router, dependencies=[Depends(authenticate)])

    if serve_ui:
        ui_dir = Path(settings.ui_dir) if settings.ui_dir else default_ui_dir()
        if (ui_dir / "index.html").is_file():
            app.mount("/", StaticFiles(directory=str(ui_dir), html=True), name="ui")

    return app
