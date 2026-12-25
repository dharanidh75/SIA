"""Application factory: wiring only.

Nothing here decides anything. The factory builds the engine, applies
migrations, optionally seeds the starter curriculum, constructs the services and
mounts the controllers.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from fastapi import FastAPI
from sqlalchemy.orm import Session, sessionmaker

from sia import __version__
from sia.config import Settings
from sia.controllers.learner_controller import router as learner_router
from sia.controllers.practice_controller import router as practice_router
from sia.controllers.progress_controller import router as progress_router
from sia.controllers.roadmap_controller import router as roadmap_router
from sia.controllers.tutor_controller import router as tutor_router
from sia.db.migrate import apply_migrations
from sia.db.seed import seed
from sia.db.session import build_engine, build_session_factory, ensure_parent_dir
from sia.services.application import LearningService, RoadmapService
from sia.services.llm import build_roadmap_planner, build_tutor
from sia.services.mastery import EwmaMasteryModel
from sia.services.planner import AdaptivePlanner
from sia.services.scheduling import MasteryIntervalScheduler
from sia.controllers.deps import Services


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
    return Services(
        mastery_model=mastery_model,
        scheduler=scheduler,
        planner=planner,
        tutor=tutor,
        roadmap_planner=roadmap_planner,
        learning=LearningService(
            mastery_model=mastery_model,
            scheduler=scheduler,
            planner=planner,
            mastery_threshold=settings.mastery_threshold,
            prerequisite_threshold=settings.prerequisite_threshold,
        ),
        roadmaps=RoadmapService(roadmap_planner),
    )


def create_app(
    settings: Optional[Settings] = None,
    session_factory: Optional[sessionmaker[Session]] = None,
    *,
    seed_curriculum: bool = True,
) -> FastAPI:
    settings = settings or Settings.from_env()

    if session_factory is None:
        ensure_parent_dir(settings.database_url)
        apply_migrations(settings.database_url)
        session_factory = build_session_factory(build_engine(settings.database_url))

    if seed_curriculum:
        with session_factory() as session:
            seed(session)

    app = FastAPI(
        title="SIA",
        version=__version__,
        description=(
            "Self-improving learning loop: attempts update mastery, mastery drives "
            "the review schedule, the schedule decides what is served next."
        ),
    )
    app.state.settings = settings
    app.state.session_factory = session_factory
    app.state.services = build_services(settings)

    for router in (
        learner_router,
        roadmap_router,
        practice_router,
        progress_router,
        tutor_router,
    ):
        app.include_router(router)

    return app
