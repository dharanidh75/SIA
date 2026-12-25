"""Roadmap read and confirm endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from sia.controllers.deps import get_repos, require_learner
from sia.models.repositories import Repositories
from sia.models.value_objects import GoalStatus, RoadmapStatus
from sia.views.presenters import RoadmapOut, roadmap_view

router = APIRouter(tags=["roadmaps"])


@router.get("/api/roadmaps/{roadmap_id}", response_model=RoadmapOut)
def get_roadmap(roadmap_id: str, repos: Repositories = Depends(get_repos)) -> RoadmapOut:
    roadmap = repos.roadmaps.get(roadmap_id)
    if roadmap is None:
        raise HTTPException(status_code=404, detail=f"roadmap {roadmap_id} not found")
    goal = repos.goals.get(roadmap.goal_id)
    learner_id = goal.learner_id if goal else ""
    concepts = repos.concepts.by_ids(roadmap.concepts_in_order())
    mastery = repos.mastery.get_map(learner_id) if learner_id else {}
    return roadmap_view(roadmap, concepts, mastery)


@router.post("/api/roadmaps/{roadmap_id}/confirm", response_model=RoadmapOut)
def confirm_roadmap(roadmap_id: str, repos: Repositories = Depends(get_repos)) -> RoadmapOut:
    """Promote a draft roadmap to active and activate its goal.

    Only one roadmap per goal is active: confirming a newer version retires the
    older one, so a learner is never working through two plans at once.
    """
    roadmap = repos.roadmaps.get(roadmap_id)
    if roadmap is None:
        raise HTTPException(status_code=404, detail=f"roadmap {roadmap_id} not found")
    goal = repos.goals.get(roadmap.goal_id)
    if goal is None:
        raise HTTPException(status_code=409, detail="the roadmap has no goal")

    for other in repos.goals.list_for_learner(goal.learner_id):
        if other.id != goal.id and other.status == GoalStatus.ACTIVE.value:
            repos.goals.set_status(other.id, GoalStatus.DRAFT.value)

    repos.roadmaps.set_status(roadmap_id, RoadmapStatus.ACTIVE.value)
    repos.goals.set_status(goal.id, GoalStatus.ACTIVE.value)

    refreshed = repos.roadmaps.get(roadmap_id)
    concepts = repos.concepts.by_ids(refreshed.concepts_in_order())
    return roadmap_view(refreshed, concepts, repos.mastery.get_map(goal.learner_id))
