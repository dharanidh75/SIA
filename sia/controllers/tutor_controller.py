"""Lesson, teaching-policy and health endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from sia.controllers.deps import (
    Services,
    get_repos,
    get_services,
    require_learner,
)
from sia.models.repositories import Repositories
from sia.models.value_objects import MasteryBand
from sia.services.ports import Lesson
from sia.views.presenters import (
    HealthOut,
    LessonOut,
    TeachingPolicyOut,
    health_view,
    lesson_view,
    teaching_view,
)

router = APIRouter(tags=["tutor"])


@router.get("/api/concepts/{concept_slug}/lesson", response_model=LessonOut)
def explain(
    concept_slug: str,
    learner_id: str | None = None,
    repos: Repositories = Depends(get_repos, scope="function"),
    services: Services = Depends(get_services),
) -> LessonOut:
    """A lesson for one concept, taught in the shape the policy picks.

    Pass ``learner_id`` and the lesson is pitched at that learner's band, taught
    in the approach that has worked on them, and recorded as an explanation so
    the policy can learn from what happens next.
    """
    concept = repos.concepts.get_by_slug(concept_slug)
    if concept is None:
        raise HTTPException(status_code=404, detail=f"concept {concept_slug} not found")

    if not learner_id:
        choice = services.policy.choose(totals={}, band=MasteryBand.UNSEEN)
        lesson = services.tutor.explain(
            concept=concept, approach=choice.approach, depth=choice.depth
        )
        return lesson_view(lesson)

    if repos.learners.get(learner_id) is None:
        raise HTTPException(status_code=404, detail=f"learner {learner_id} not found")
    mastery = repos.mastery.get(learner_id, concept.id)
    teaching = services.tutoring.begin(
        repos, learner_id=learner_id, concept=concept, mastery=mastery
    )
    body = "".join(teaching.stream.tokens).strip()
    services.tutoring.record_explanation(
        repos, learner_id=learner_id, session=teaching, body=body
    )
    return lesson_view(
        Lesson(
            concept_slug=concept.slug,
            title=concept.name,
            body=body,
            source=teaching.stream.source,
            approach=teaching.approach,
            depth=teaching.depth,
        )
    )


@router.get("/api/learners/{learner_id}/teaching", response_model=TeachingPolicyOut)
def teaching_policy(
    learner_id: str,
    concept_slug: str | None = None,
    repos: Repositories = Depends(get_repos, scope="function"),
    services: Services = Depends(get_services),
) -> TeachingPolicyOut:
    """How SIA has decided to teach this learner, and the record behind it.

    Every approach with its attempt count and mean score, the one the policy
    would pick next, and why. This is the audit trail for the second thing the
    system learns.
    """
    require_learner(repos, learner_id)
    concept = None
    if concept_slug:
        concept = repos.concepts.get_by_slug(concept_slug)
        if concept is None:
            raise HTTPException(
                status_code=404, detail=f"concept {concept_slug} not found"
            )
    return teaching_view(
        services.tutoring.policy_view(repos, learner_id=learner_id, concept=concept)
    )


@router.get("/health", response_model=HealthOut)
def health(
    repos: Repositories = Depends(get_repos, scope="function"),
    services: Services = Depends(get_services),
) -> HealthOut:
    from sia import __version__

    concepts = repos.concepts.all()
    return health_view(
        version=__version__,
        tutor=services.tutor.backend,
        grader=services.grader.backend,
        roadmap_planner=services.roadmap_planner.backend,
        database=repos.session.get_bind().dialect.name,
        concepts=len(concepts),
        practice_items=repos.items.count(
            (repos.accounts.learner or "") if repos.accounts.subject else None
        ),
        approaches=repos.approaches.count(),
        explanations=repos.explanations.count()
        if not repos.accounts.subject
        else repos.explanations.count_for_learner(repos.accounts.learner or ""),
    )
