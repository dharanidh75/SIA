from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Iterator, Optional

from sia.models.entities import (
    Concept,
    Milestone,
)


@dataclass(frozen=True)
class ConceptProgress:
    concept: Concept
    score: float
    band: str
    evidence_count: int
    last_attempt_at: Optional[datetime] = None


@dataclass(frozen=True)
class MilestoneProgress:
    milestone: Milestone
    concepts: list[ConceptProgress]
    completed: bool
    is_active: bool


@dataclass
class ChatReply:
    text: str
    meta: dict


@dataclass
class ChatFinish:
    """What a turn produces once the stream has been read."""

    tail: str
    meta: dict


@dataclass
class ChatTurn:
    """A reply being written: tokens now, the rest when ``finish`` is called."""

    tokens: Iterator[str]
    finish: Callable[[str], ChatFinish]


@dataclass
class SessionSnapshot:
    session_id: str
    learner_id: str
    roadmap_status: str
    current_tech_stack: str
    current_day: int
    day_completed: bool
    active_node_title: Optional[str]
    goal_statement: str = ""
    roadmap_id: Optional[str] = None
    practice_item: Optional[dict] = None


@dataclass
class AnswerResult:
    attempt_id: str
    concept_name: str
    outcome: str
    mastery: float
    band: str
    interval_days: float
    due_at: datetime
    message: str
    next_item: Optional[dict] = None
    grade: Optional[float] = None
    graded_by: str = "self"
    feedback: str = ""
    approach: str = ""
    approach_name: str = ""
