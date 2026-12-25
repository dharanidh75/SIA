"""The practice loop: what to answer next, and recording an answer."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from sia.controllers.deps import Services, active_roadmap, get_repos, get_services, require_learner
from sia.models.repositories import Repositories
from sia.models.value_objects import Outcome, utcnow
from sia.views.presenters import AttemptOut, ConceptRef, DecisionOut, decision_view
from sia.views.schemas import SubmitAttemptRequest

router = APIRouter(tags=["practice"])


@router.get("/api/learners/{learner_id}/next", response_model=DecisionOut)
def next_item(
    learner_id: str,
    repos: Repositories = Depends(get_repos),
    services: Services = Depends(get_services),
) -> DecisionOut:
    """The next practice item, with the reason it was chosen."""
    require_learner(repos, learner_id)
    roadmap = active_roadmap(repos, learner_id)
    decision = services.learning.next_decision(
        repos, learner_id=learner_id, roadmap=roadmap, now=utcnow()
    )
    if decision is None:
        raise HTTPException(status_code=404, detail="this roadmap has no practice items")
    return decision_view(decision)


@router.post("/api/learners/{learner_id}/attempts", response_model=AttemptOut, status_code=201)
def submit_attempt(
    learner_id: str,
    body: SubmitAttemptRequest,
    repos: Repositories = Depends(get_repos),
    services: Services = Depends(get_services),
) -> AttemptOut:
    """Record an answer and return the updated estimate, schedule and next item."""
    require_learner(repos, learner_id)
    item = repos.items.get(body.practice_item_id)
    if item is None:
        raise HTTPException(status_code=404, detail=f"practice item {body.practice_item_id} not found")
    roadmap = active_roadmap(repos, learner_id)

    result = services.learning.record_attempt(
        repos,
        learner_id=learner_id,
        item=item,
        outcome=Outcome.parse(body.outcome),
        response_text=body.response,
        latency_ms=body.latency_ms,
        at=utcnow(),
        roadmap=roadmap,
    )
    return AttemptOut(
        id=result.attempt.id,
        practice_item_id=result.attempt.practice_item_id,
        concept=ConceptRef(
            id=result.concept.id, slug=result.concept.slug, name=result.concept.name
        ),
        outcome=result.attempt.outcome,
        attempted_at=result.attempt.attempted_at,
        mastery=result.mastery.score,
        band=result.mastery.band.value,
        interval_days=result.card.interval_days,
        due_at=result.card.due_at,
        next=decision_view(result.next),
    )
