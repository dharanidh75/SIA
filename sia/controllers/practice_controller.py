"""The practice loop: what to answer next, and recording an answer."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException

from sia.controllers.answers import once
from sia.controllers.deps import (
    Services,
    active_roadmap,
    get_repos,
    get_services,
    require_learner,
)
from sia.models.repositories import Repositories
from sia.models.value_objects import OUTCOME_SCORE, Outcome, utcnow
from sia.services.teaching import approach_name
from sia.views.presenters import AttemptOut, ConceptRef, DecisionOut, decision_view
from sia.views.schemas import SubmitAttemptRequest

router = APIRouter(tags=["practice"])


def _approach_of(repos: Repositories, explanation_id: str | None) -> tuple[str, int]:
    if not explanation_id:
        return "", 0
    explanation = repos.explanations.get(explanation_id)
    if explanation is None:
        return "", 0
    return explanation.approach_code, explanation.depth


@router.get("/api/learners/{learner_id}/next", response_model=DecisionOut)
def next_item(
    learner_id: str,
    repos: Repositories = Depends(get_repos, scope="function"),
    services: Services = Depends(get_services),
) -> DecisionOut:
    """The next concept, with the reason it was chosen and a question written for it."""
    require_learner(repos, learner_id)
    roadmap = active_roadmap(repos, learner_id)
    decision = services.learning.next_decision(
        repos, learner_id=learner_id, roadmap=roadmap, now=utcnow()
    )
    if decision is None:
        raise HTTPException(
            status_code=404, detail="this roadmap has no concepts to serve"
        )
    if decision.item is None:
        item = services.tutoring.ensure_item(
            repos,
            learner_id=learner_id,
            concept=decision.concept,
            mastery=repos.mastery.get(learner_id, decision.concept.id),
        )
        decision = decision.with_item(item)
    approach, depth = _approach_of(repos, decision.item.explanation_id)
    return decision_view(decision, approach=approach, depth=depth)


@router.post(
    "/api/learners/{learner_id}/attempts", response_model=AttemptOut, status_code=201
)
def submit_attempt(
    learner_id: str,
    body: SubmitAttemptRequest,
    idempotency_key: str | None = Header(None, pattern=r"^[a-zA-Z0-9._:-]{1,96}$"),
    repos: Repositories = Depends(get_repos, scope="function"),
    services: Services = Depends(get_services),
) -> AttemptOut:
    return once(
        repos.accounts,
        learner_id,
        idempotency_key,
        body,
        AttemptOut,
        lambda: _submit(learner_id, body, repos, services),
    )


def _submit(learner_id, body, repos, services):
    """Record an answer: graded from the text, or overridden with an outcome."""
    require_learner(repos, learner_id)
    item = repos.items.get(body.practice_item_id, learner_id)
    if item is None:
        raise HTTPException(
            status_code=404, detail=f"practice item {body.practice_item_id} not found"
        )
    concept = repos.concepts.get(item.concept_id)
    if concept is None:
        raise HTTPException(status_code=409, detail="the practice item has no concept")
    roadmap = active_roadmap(repos, learner_id)

    if body.outcome:
        outcome = Outcome.parse(body.outcome)
        grade = OUTCOME_SCORE[outcome]
        graded_by, feedback = "self", ""
    elif body.response.strip():
        judged = services.tutoring.grade(
            concept=concept, item=item, answer=body.response
        )
        outcome, grade = judged.outcome, judged.score
        graded_by, feedback = judged.graded_by, judged.feedback
    else:
        raise HTTPException(
            status_code=422,
            detail="send a written answer to be graded, or an outcome to override",
        )

    result = services.learning.record_attempt(
        repos,
        learner_id=learner_id,
        item=item,
        outcome=outcome,
        response_text=body.response,
        latency_ms=body.latency_ms,
        at=utcnow(),
        roadmap=roadmap,
        grade=grade,
        graded_by=graded_by,
        feedback=feedback,
    )
    following = result.next
    approach, depth = "", 0
    if following is not None:
        following = following.with_item(
            services.tutoring.ensure_item(
                repos,
                learner_id=learner_id,
                concept=following.concept,
                mastery=repos.mastery.get(learner_id, following.concept.id),
            )
        )
        approach, depth = _approach_of(repos, following.item.explanation_id)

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
        next=decision_view(following, approach=approach, depth=depth),
        grade=grade,
        graded_by=graded_by,
        feedback=feedback,
        approach=approach,
        approach_name=approach_name(approach) if approach else "",
    )
