"""Response contracts for the browser app.

The React app was written against v1's shapes, so these presenters reproduce
those shapes from the v2 snapshot: same field names, same meaning where the
meaning still exists, and an explicit note in the README where it does not
(``current_tech_stack`` is the goal statement, a "day" is a milestone).

Two things are new, because the app now shows them: an answer carries the grade
and the feedback that produced it, and the sidebar carries the teaching policy
so the learner can see how SIA has decided to teach them.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel

from sia.services.companion import AnswerResult, SessionSnapshot


class SessionCard(BaseModel):
    session_id: str
    user_id: str
    roadmap_status: str
    current_tech_stack: str
    current_day: int
    day_completed: bool
    active_node_title: Optional[str] = None
    practice_item: Optional[dict] = None


class MilestoneCard(BaseModel):
    id: str
    title: str
    description: str
    phase: str
    order_index: int
    completed: bool
    is_active: bool
    concepts: list[dict]


class RoadmapCard(BaseModel):
    roadmap_id: Optional[str] = None
    goal: str = ""
    status: str = "none"
    milestones: list[MilestoneCard] = []
    active_node: Optional[str] = None
    current_day: int = 1
    day_completed: bool = False
    practice_item: Optional[dict] = None
    teaching: Optional[dict] = None


class AnswerCard(BaseModel):
    success: bool
    message: str
    attempt_id: str
    concept: str
    outcome: str
    mastery: float
    band: str
    interval_days: float
    due_at: datetime
    practice_item: Optional[dict] = None
    grade: Optional[float] = None
    graded_by: str = "self"
    feedback: str = ""
    approach: str = ""
    approach_name: str = ""


class ActionCard(BaseModel):
    success: bool
    message: str
    day_completed: Optional[bool] = None
    next_milestone_id: Optional[str] = None
    next_milestone: Optional[str] = None
    remaining: list[str] = []


class DemoCard(BaseModel):
    card: Optional[dict[str, str]] = None
    concept_slug: Optional[str] = None
    component_type: str
    code: str
    title: str
    description: str
    source: str


class DemoEnvelope(BaseModel):
    generated_code: Optional[DemoCard] = None
    message: str = ""


class NewsArticleCard(BaseModel):
    tag: str
    title: str
    summary: str
    source: str
    url: str = ""


class NewsCard(BaseModel):
    headline: Optional[str] = None
    articles: list[NewsArticleCard] = []
    source: str = "none"
    message: str = ""


def session_card(snapshot: SessionSnapshot) -> SessionCard:
    return SessionCard(
        session_id=snapshot.session_id,
        user_id=snapshot.learner_id,
        roadmap_status=snapshot.roadmap_status,
        current_tech_stack=snapshot.current_tech_stack,
        current_day=snapshot.current_day,
        day_completed=snapshot.day_completed,
        active_node_title=snapshot.active_node_title,
        practice_item=snapshot.practice_item,
    )


def roadmap_card(payload: dict) -> RoadmapCard:
    return RoadmapCard(
        roadmap_id=payload.get("roadmap_id"),
        goal=payload.get("goal", ""),
        status=payload.get("status", "none"),
        milestones=[
            MilestoneCard(**milestone) for milestone in payload.get("milestones", [])
        ],
        active_node=payload.get("active_node"),
        current_day=payload.get("current_day", 1),
        day_completed=payload.get("day_completed", False),
        practice_item=payload.get("practice_item"),
        teaching=payload.get("teaching"),
    )


def answer_card(result: AnswerResult) -> AnswerCard:
    return AnswerCard(
        success=True,
        message=result.message,
        attempt_id=result.attempt_id,
        concept=result.concept_name,
        outcome=result.outcome,
        mastery=result.mastery,
        band=result.band,
        interval_days=result.interval_days,
        due_at=result.due_at,
        practice_item=result.next_item,
        grade=result.grade,
        graded_by=result.graded_by,
        feedback=result.feedback,
        approach=result.approach,
        approach_name=result.approach_name,
    )
