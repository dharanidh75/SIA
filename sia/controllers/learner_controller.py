"""Learner, goal and study-session endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from sia.controllers.deps import (
    Services,
    get_repos,
    get_services,
    require_learner,
)
from sia.models.entities import Goal, Learner, StudySession, Turn
from sia.models.repositories import Repositories
from sia.models.value_objects import GoalStatus, TurnRole, new_id, utcnow
from sia.views.presenters import (
    GoalOut,
    LearnerOut,
    SessionOut,
    TurnOut,
    learner_view,
    roadmap_view,
)
from sia.views.schemas import (
    CreateGoalRequest,
    CreateLearnerRequest,
    TurnRequest,
)

router = APIRouter(tags=["learners"])


@router.post("/api/learners", response_model=LearnerOut, status_code=201)
def create_learner(
    body: CreateLearnerRequest,
    repos: Repositories = Depends(get_repos, scope="function"),
) -> LearnerOut:
    """Create a learner. Handles are unique; re-posting one is a 409, not a silent reuse."""
    if repos.learners.get_by_handle(body.handle) is not None:
        raise HTTPException(
            status_code=409, detail=f"handle {body.handle!r} already exists"
        )
    learner = repos.learners.add(
        Learner(id=new_id(), handle=body.handle, created_at=utcnow())
    )
    repos.accounts.bind(learner.id)
    return learner_view(learner)


@router.get("/api/learners/{learner_id}", response_model=LearnerOut)
def get_learner(
    learner_id: str, repos: Repositories = Depends(get_repos, scope="function")
) -> LearnerOut:
    learner = require_learner(repos, learner_id)
    return learner_view(
        learner,
        goals=len(repos.goals.list_for_learner(learner_id)),
        attempts=repos.attempts.count_for_learner(learner_id),
    )


@router.post(
    "/api/learners/{learner_id}/goals", response_model=GoalOut, status_code=201
)
def create_goal(
    learner_id: str,
    body: CreateGoalRequest,
    repos: Repositories = Depends(get_repos, scope="function"),
    services: Services = Depends(get_services),
) -> GoalOut:
    """Create a goal and draft a roadmap for it. The roadmap starts as a draft."""
    require_learner(repos, learner_id)
    goal = repos.goals.add(
        Goal(
            id=new_id(),
            learner_id=learner_id,
            statement=body.statement,
            status=GoalStatus.DRAFT.value,
            created_at=utcnow(),
        )
    )
    roadmap = services.roadmaps.draft(repos, goal=goal)
    concepts = repos.concepts.by_ids(roadmap.concepts_in_order())
    return GoalOut(
        id=goal.id,
        learner_id=goal.learner_id,
        statement=goal.statement,
        status=goal.status,
        created_at=goal.created_at,
        roadmap=roadmap_view(roadmap, concepts, repos.mastery.get_map(learner_id)),
    )


@router.post(
    "/api/learners/{learner_id}/sessions", response_model=SessionOut, status_code=201
)
def start_session(
    learner_id: str,
    repos: Repositories = Depends(get_repos, scope="function"),
) -> SessionOut:
    require_learner(repos, learner_id)
    session = repos.study_sessions.add(
        StudySession(id=new_id(), learner_id=learner_id, started_at=utcnow())
    )
    return SessionOut(
        id=session.id, learner_id=session.learner_id, started_at=session.started_at
    )


@router.post(
    "/api/sessions/{session_id}/turns", response_model=TurnOut, status_code=201
)
def add_turn(
    session_id: str,
    body: TurnRequest,
    repos: Repositories = Depends(get_repos, scope="function"),
) -> TurnOut:
    """Persist a turn. v1 kept the conversation in a process-local dict; this is the fix."""
    if repos.study_sessions.get(session_id) is None:
        raise HTTPException(status_code=404, detail=f"session {session_id} not found")
    turn = repos.study_sessions.add_turn(
        Turn.of(
            session_id=session_id,
            role=TurnRole(body.role),
            content=body.content,
            at=utcnow(),
            new_id=new_id(),
        )
    )
    return TurnOut(
        id=turn.id,
        session_id=turn.session_id,
        role=turn.role,
        content=turn.content,
        created_at=turn.created_at,
    )


@router.get("/api/sessions/{session_id}/turns", response_model=list[TurnOut])
def list_turns(
    session_id: str, repos: Repositories = Depends(get_repos, scope="function")
) -> list[TurnOut]:
    if repos.study_sessions.get(session_id) is None:
        raise HTTPException(status_code=404, detail=f"session {session_id} not found")
    return [
        TurnOut(
            id=turn.id,
            session_id=turn.session_id,
            role=turn.role,
            content=turn.content,
            created_at=turn.created_at,
        )
        for turn in repos.study_sessions.turns(session_id)
    ]
