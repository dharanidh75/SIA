"""Lesson and health endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from sia.controllers.deps import Services, get_repos, get_services
from sia.models.repositories import Repositories
from sia.views.presenters import HealthOut, LessonOut, health_view, lesson_view

router = APIRouter(tags=["tutor"])


@router.get("/api/concepts/{concept_slug}/lesson", response_model=LessonOut)
def explain(
    concept_slug: str,
    learner_id: str | None = None,
    repos: Repositories = Depends(get_repos),
    services: Services = Depends(get_services),
) -> LessonOut:
    """A lesson for one concept, from whichever tutor adapter is configured.

    Pass ``learner_id`` to have the lesson pitched at the learner's current band.
    """
    concept = repos.concepts.get_by_slug(concept_slug)
    if concept is None:
        raise HTTPException(status_code=404, detail=f"concept {concept_slug} not found")

    mastery = None
    if learner_id:
        if repos.learners.get(learner_id) is None:
            raise HTTPException(status_code=404, detail=f"learner {learner_id} not found")
        mastery = repos.mastery.get(learner_id, concept.id)

    return lesson_view(services.tutor.explain(concept=concept, mastery=mastery))


@router.get("/health", response_model=HealthOut)
def health(
    repos: Repositories = Depends(get_repos), services: Services = Depends(get_services)
) -> HealthOut:
    from sia import __version__
    from sia.config import sqlite_path

    return health_view(
        version=__version__,
        tutor=services.tutor.backend,
        roadmap_planner=services.roadmap_planner.backend,
        database=sqlite_path(repos.session.get_bind().url.render_as_string(hide_password=False)),
        concepts=len(repos.concepts.all()),
        practice_items=sum(
            len(repos.items.items_for_concept(concept.id)) for concept in repos.concepts.all()
        ),
    )
