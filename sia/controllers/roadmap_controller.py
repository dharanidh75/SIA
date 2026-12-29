"""Roadmap read and confirm endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from sia.controllers.deps import Services, get_repos, get_services
from sia.models.repositories import Repositories
from sia.views.presenters import RoadmapOut, roadmap_view

router = APIRouter(tags=["roadmaps"])


@router.get("/api/roadmaps/{roadmap_id}", response_model=RoadmapOut)
def get_roadmap(
    roadmap_id: str, repos: Repositories = Depends(get_repos, scope="function")
) -> RoadmapOut:
    roadmap = repos.roadmaps.get(roadmap_id)
    if roadmap is None:
        raise HTTPException(status_code=404, detail=f"roadmap {roadmap_id} not found")
    goal = repos.goals.get(roadmap.goal_id)
    learner_id = goal.learner_id if goal else ""
    concepts = repos.concepts.by_ids(roadmap.concepts_in_order())
    mastery = repos.mastery.get_map(learner_id) if learner_id else {}
    return roadmap_view(roadmap, concepts, mastery)


@router.post("/api/roadmaps/{roadmap_id}/confirm", response_model=RoadmapOut)
def confirm_roadmap(
    roadmap_id: str,
    repos: Repositories = Depends(get_repos, scope="function"),
    services: Services = Depends(get_services),
) -> RoadmapOut:
    """Promote a draft roadmap to active, retiring any older active plan."""
    roadmap = repos.roadmaps.get(roadmap_id)
    if roadmap is None:
        raise HTTPException(status_code=404, detail=f"roadmap {roadmap_id} not found")
    goal = repos.goals.get(roadmap.goal_id)
    if goal is None:
        raise HTTPException(status_code=409, detail="the roadmap has no goal")

    refreshed = services.roadmaps.confirm(repos, roadmap=roadmap)
    concepts = repos.concepts.by_ids(refreshed.concepts_in_order())
    return roadmap_view(refreshed, concepts, repos.mastery.get_map(goal.learner_id))
