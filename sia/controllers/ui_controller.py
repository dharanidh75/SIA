"""The endpoints the React app calls.

These are the v1 paths, served from the v2 loop. The controller stays thin: it
validates the body, asks ``CompanionService`` one question, and hands the answer
to a presenter.

``POST /chat/stream`` is a real token stream: the tutor's words are forwarded as
they are written, then one ``[META]`` packet carries the session state and the
check question the tutor wrote for the lesson. The stream owns its own database
session, because a streaming response outlives the request that started it.
"""

from __future__ import annotations

import json
import logging
import re

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import StreamingResponse

from sia.controllers.answers import once
from sia.controllers.deps import Services, get_repos, get_services
from sia.models.repositories import Repositories
from sia.views.schemas import (
    ChatStreamRequest,
    SessionActionRequest,
    SessionInitRequest,
    UiAttemptRequest,
    UiDemoRequest,
)
from sia.views.ui_presenters import (
    ActionCard,
    AnswerCard,
    DemoEnvelope,
    NewsCard,
    RoadmapCard,
    SessionCard,
    answer_card,
    roadmap_card,
    session_card,
)

router = APIRouter(tags=["app"])

_WORD = re.compile(r"\s*\S+\s*")


def _sse(token: str) -> str:
    """One SSE event. Newlines travel escaped so every event stays on one line."""
    if token.startswith("[META]"):
        token = " " + token
    return "data: " + token.replace("\r", "").replace("\n", "\\n") + "\n\n"


@router.post("/session/init", response_model=SessionCard)
def session_init(
    body: SessionInitRequest,
    repos: Repositories = Depends(get_repos, scope="function"),
    services: Services = Depends(get_services),
) -> SessionCard:
    session = services.companion.start_or_resume(
        repos, session_id=body.session_id, user_name=body.user_name
    )
    return session_card(services.companion.snapshot(repos, session_id=session.id))


@router.get("/session/{session_id}/state", response_model=SessionCard)
def session_state(
    session_id: str,
    repos: Repositories = Depends(get_repos, scope="function"),
    services: Services = Depends(get_services),
) -> SessionCard:
    return session_card(services.companion.snapshot(repos, session_id=session_id))


@router.get("/roadmap/{session_id}", response_model=RoadmapCard)
def roadmap(
    session_id: str,
    repos: Repositories = Depends(get_repos, scope="function"),
    services: Services = Depends(get_services),
) -> RoadmapCard:
    return roadmap_card(
        services.companion.roadmap_payload(repos, session_id=session_id)
    )


@router.post("/roadmap/advance", response_model=ActionCard)
def advance(
    body: SessionActionRequest,
    repos: Repositories = Depends(get_repos, scope="function"),
    services: Services = Depends(get_services),
) -> ActionCard:
    return ActionCard(**services.companion.advance(repos, session_id=body.session_id))


@router.post("/day/complete", response_model=ActionCard)
def complete_day(
    body: SessionActionRequest,
    repos: Repositories = Depends(get_repos, scope="function"),
    services: Services = Depends(get_services),
) -> ActionCard:
    return ActionCard(
        **services.companion.complete_day(repos, session_id=body.session_id)
    )


@router.post("/attempt", response_model=AnswerCard)
def submit_attempt(
    body: UiAttemptRequest,
    idempotency_key: str | None = Header(None, pattern=r"^[a-zA-Z0-9._:-]{1,96}$"),
    repos: Repositories = Depends(get_repos, scope="function"),
    services: Services = Depends(get_services),
) -> AnswerCard:
    session = repos.study_sessions.get(body.session_id)
    if not session:
        raise LookupError("Unknown session")
    learner_id = session.learner_id
    return once(
        repos.accounts,
        learner_id,
        idempotency_key,
        body,
        AnswerCard,
        lambda: _submit(learner_id, body, repos, services),
    )


def _submit(learner_id, body, repos, services):
    """An answer, graded by the model. ``outcome`` is the manual override."""
    if not body.outcome and not body.response.strip():
        raise HTTPException(
            status_code=422,
            detail="send a written answer to be graded, or an outcome to override",
        )
    result = services.companion.record_answer(
        repos,
        session_id=body.session_id,
        practice_item_id=body.practice_item_id,
        outcome=body.outcome,
        response=body.response,
        latency_ms=body.latency_ms,
    )
    return answer_card(result)


@router.get("/news/{session_id}", response_model=NewsCard)
def news(
    session_id: str,
    repos: Repositories = Depends(get_repos, scope="function"),
    services: Services = Depends(get_services),
) -> NewsCard:
    return NewsCard(**services.companion.news_for(repos, session_id=session_id))


@router.get("/demo/{session_id}", response_model=DemoEnvelope)
def demo(
    session_id: str,
    concept: str | None = None,
    repos: Repositories = Depends(get_repos, scope="function"),
    services: Services = Depends(get_services),
) -> DemoEnvelope:
    payload = services.companion.demo_for(
        repos, session_id=session_id, concept_slug=concept
    )
    return DemoEnvelope(generated_code=payload)


@router.post("/demo/generate", response_model=DemoEnvelope)
def generate_demo(
    body: UiDemoRequest,
    repos: Repositories = Depends(get_repos, scope="function"),
    services: Services = Depends(get_services),
) -> DemoEnvelope:
    payload = services.companion.demo_for(
        repos, session_id=body.session_id, concept_slug=body.concept
    )
    if payload is None:
        return DemoEnvelope(
            generated_code=None, message="Nothing on this roadmap to demo yet."
        )
    return DemoEnvelope(
        generated_code=payload, message=f"Demo of {payload['title']} is ready."
    )


@router.post("/chat/stream")
def chat_stream(
    body: ChatStreamRequest,
    request: Request,
    services: Services = Depends(get_services),
) -> StreamingResponse:
    session = request.app.state.session_factory()
    repos = Repositories(session)
    try:
        from sia.controllers.deps import scope

        scope(request, repos)
        turn = services.companion.respond_stream(
            repos, session_id=body.session_id, message=body.user_input
        )
    except Exception:
        repos.rollback()
        session.close()
        raise

    def events():
        written: list[str] = []
        try:
            for token in turn.tokens:
                written.append(token)
                yield _sse(token)
            finished = turn.finish("".join(written))
            repos.commit()
        except Exception as exc:
            logging.getLogger(__name__).warning(
                "lesson_interrupted error=%s", type(exc).__name__
            )
            repos.rollback()
            yield (
                "data: [META]"
                + json.dumps({"error": "Lesson interrupted. Please retry."})
                + "\n\n"
            )
            return
        finally:
            session.close()
        for token in _WORD.findall(finished.tail):
            yield _sse(token)
        yield "data: [META]" + json.dumps(finished.meta) + "\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
