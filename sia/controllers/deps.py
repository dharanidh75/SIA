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


def get_repos(request: Request) -> Iterator[Repositories]:
    """One transaction per request: commit on success, roll back on any error."""
    session = request.app.state.session_factory()
    repos = Repositories(session)
    try:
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
    goals = [goal for goal in repos.goals.list_for_learner(learner_id) if goal.status == "active"]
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
