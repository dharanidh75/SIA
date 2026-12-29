"""Progress: mastery per concept, what is due, and what comes next."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from sia.controllers.deps import (
    Services,
    active_roadmap,
    get_repos,
    get_services,
    require_learner,
)
from sia.models.repositories import Repositories
from sia.models.value_objects import utcnow
from sia.views.presenters import ProgressOut, decision_view, progress_view

router = APIRouter(tags=["progress"])


@router.get("/api/learners/{learner_id}/progress", response_model=ProgressOut)
def get_progress(
    learner_id: str,
    repos: Repositories = Depends(get_repos, scope="function"),
    services: Services = Depends(get_services),
) -> ProgressOut:
    require_learner(repos, learner_id)
    roadmap = active_roadmap(repos, learner_id)
    concept_ids = roadmap.concepts_in_order()
    now = utcnow()

    view = progress_view(
        learner_id=learner_id,
        concepts=repos.concepts.by_ids(concept_ids),
        mastery=repos.mastery.get_map(learner_id),
        due_concept_ids=services.learning.due_concept_ids(
            repos, learner_id=learner_id, now=now
        ),
        now=now,
    )
    decision = services.learning.next_decision(
        repos, learner_id=learner_id, roadmap=roadmap, now=now
    )
    approach, depth = "", 0
    if (
        decision is not None
        and decision.item is not None
        and decision.item.explanation_id
    ):
        explanation = repos.explanations.get(decision.item.explanation_id)
        if explanation is not None:
            approach, depth = explanation.approach_code, explanation.depth
    return view.model_copy(
        update={"next": decision_view(decision, approach=approach, depth=depth)}
    )
