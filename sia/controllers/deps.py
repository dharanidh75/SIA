"""Wiring shared by every controller: the unit of work and the services."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator

from fastapi import HTTPException, Request

from sia.models.entities import Roadmap
from sia.models.repositories import Repositories
from sia.services.application import LearningService, RoadmapService
from sia.services.companion import CompanionService
from sia.services.mastery import MasteryModel
from sia.services.planner import AdaptivePlanner
from sia.services.ports import GraderPort, RoadmapPlannerPort, TutorPort
from sia.services.scheduling import ReviewScheduler
from sia.services.teaching import TeachingPolicy
from sia.services.tutoring import TutoringService


@dataclass
class Services:
    mastery_model: MasteryModel
    scheduler: ReviewScheduler
    planner: AdaptivePlanner
    tutor: TutorPort
    grader: GraderPort
    roadmap_planner: RoadmapPlannerPort
    policy: TeachingPolicy
    learning: LearningService
    roadmaps: RoadmapService
    tutoring: TutoringService
    companion: CompanionService


def scope(request: Request, repos: Repositories):
    subject = getattr(request.state, "subject", None)
    route = request.scope["route"].path
    repos.accounts.scope(
        subject, request.method == "POST" or route.endswith(("/lesson", "/next"))
    )
    if not subject:
        return
    params = request.path_params
    if "learner_id" in params:
        repos.accounts.require(params["learner_id"])
    if "learner_id" in request.query_params:
        repos.accounts.require(request.query_params["learner_id"])
    if "roadmap_id" in params:
        roadmap = repos.roadmaps.get(params["roadmap_id"])
        goal = repos.goals.get(roadmap.goal_id) if roadmap else None
        repos.accounts.require(goal.learner_id if goal else None)
    if route == "/api/learners" and repos.accounts.learner:
        raise HTTPException(409, "Account already linked")


def get_repos(request: Request) -> Iterator[Repositories]:
    """One transaction per request: commit on success, roll back on any error."""
    session = request.app.state.session_factory()
    repos = Repositories(session)
    try:
        scope(request, repos)
        yield repos
        repos.commit()
    except Exception:
        repos.rollback()
        raise
    finally:
        session.close()


def get_services(request: Request) -> Services:
    return request.app.state.services


def require_learner(repos: Repositories, learner_id: str):
    learner = repos.learners.get(learner_id)
    if learner is None:
        raise HTTPException(status_code=404, detail=f"learner {learner_id} not found")
    return learner


def active_roadmap(repos: Repositories, learner_id: str) -> Roadmap:
    """The roadmap the learner is working through: newest on the active goal."""
    goals = [
        goal
        for goal in repos.goals.list_for_learner(learner_id)
        if goal.status == "active"
    ]
    if not goals:
        raise HTTPException(
            status_code=409,
            detail="this learner has no active goal; create one with POST /api/learners/{id}/goals",
        )
    roadmap = repos.roadmaps.latest_for_goal(goals[-1].id)
    if roadmap is None or not roadmap.is_active():
        raise HTTPException(
            status_code=409,
            detail="the active goal has no confirmed roadmap; confirm one first",
        )
    return roadmap
