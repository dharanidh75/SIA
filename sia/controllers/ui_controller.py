"""The endpoints the React app calls.

These are the v1 paths, served from the v2 loop. The controller stays thin: it
validates the body, asks ``CompanionService`` one question, and hands the answer
to a presenter. The only paths here that v1 did not have are ``POST /attempt``
(the UI needs a way to say how an answer went, which v1 never asked) and
``GET /session/{id}/state``.

``POST /chat/stream`` speaks SSE because the React app reads it that way. The
reply is computed in one go and then streamed word by word for the typing
effect; newlines travel as ``\\n`` so every event stays on one line.
"""

from __future__ import annotations

import json
import re

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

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

_WORD = re.compile(r"\S+\s*")


@router.post("/session/init", response_model=SessionCard)
def session_init(
    body: SessionInitRequest,
    repos: Repositories = Depends(get_repos),
    services: Services = Depends(get_services),
) -> SessionCard:
    session = services.companion.start_or_resume(
        repos, session_id=body.session_id, user_name=body.user_name
    )
    return session_card(services.companion.snapshot(repos, session_id=session.id))


@router.get("/session/{session_id}/state", response_model=SessionCard)
def session_state(
    session_id: str,
    repos: Repositories = Depends(get_repos),
    services: Services = Depends(get_services),
) -> SessionCard:
    return session_card(services.companion.snapshot(repos, session_id=session_id))


@router.get("/roadmap/{session_id}", response_model=RoadmapCard)
def roadmap(
    session_id: str,
    repos: Repositories = Depends(get_repos),
    services: Services = Depends(get_services),
) -> RoadmapCard:
    return roadmap_card(services.companion.roadmap_payload(repos, session_id=session_id))


@router.post("/roadmap/advance", response_model=ActionCard)
def advance(
    body: SessionActionRequest,
    repos: Repositories = Depends(get_repos),
    services: Services = Depends(get_services),
) -> ActionCard:
    return ActionCard(**services.companion.advance(repos, session_id=body.session_id))


@router.post("/day/complete", response_model=ActionCard)
def complete_day(
    body: SessionActionRequest,
    repos: Repositories = Depends(get_repos),
    services: Services = Depends(get_services),
) -> ActionCard:
    return ActionCard(**services.companion.complete_day(repos, session_id=body.session_id))


@router.post("/attempt", response_model=AnswerCard)
def submit_attempt(
    body: UiAttemptRequest,
    repos: Repositories = Depends(get_repos),
    services: Services = Depends(get_services),
) -> AnswerCard:
    """How an answer went, in the learner's own words: correct, partial, missed."""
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
    repos: Repositories = Depends(get_repos),
    services: Services = Depends(get_services),
) -> NewsCard:
    return NewsCard(**services.companion.news_for(repos, session_id=session_id))


@router.get("/demo/{session_id}", response_model=DemoEnvelope)
def demo(
    session_id: str,
    concept: str | None = None,
    repos: Repositories = Depends(get_repos),
    services: Services = Depends(get_services),
) -> DemoEnvelope:
    payload = services.companion.demo_for(
        repos, session_id=session_id, concept_slug=concept
    )
    return DemoEnvelope(generated_code=payload)


@router.post("/demo/generate", response_model=DemoEnvelope)
def generate_demo(
    body: UiDemoRequest,
    repos: Repositories = Depends(get_repos),
    services: Services = Depends(get_services),
) -> DemoEnvelope:
    payload = services.companion.demo_for(
        repos, session_id=body.session_id, concept_slug=body.concept
    )
    if payload is None:
        return DemoEnvelope(generated_code=None, message="Nothing on this roadmap to demo yet.")
    return DemoEnvelope(
        generated_code=payload, message=f"Demo of {payload['title']} is ready."
    )


@router.post("/chat/stream")
def chat_stream(
    body: ChatStreamRequest,
    repos: Repositories = Depends(get_repos),
    services: Services = Depends(get_services),
) -> StreamingResponse:
    reply = services.companion.respond(
        repos, session_id=body.session_id, message=body.user_input
    )

    def events():
        for match in _WORD.finditer(reply.text):
            token = match.group(0).replace("\r", "").replace("\n", "\\n")
            yield f"data: {token}\n\n"
        yield "data: [META]" + json.dumps(reply.meta) + "\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
