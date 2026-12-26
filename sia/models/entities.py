"""Domain entities.

These are plain objects, not ORM rows: they own the behaviour that belongs to
the thing they represent, so the rules live next to the data instead of in a
controller. Persistence knows how to map them (see ``sia.models.orm``); the
entities do not know persistence exists.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Optional

from sia.models.value_objects import (
    GoalStatus,
    MasteryBand,
    Outcome,
    RoadmapStatus,
    TurnRole,
    band_for,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from sia.services.mastery import MasteryModel
    from sia.services.scheduling import ReviewScheduler


@dataclass(frozen=True)
class Learner:
    id: str
    handle: str
    created_at: datetime


@dataclass(frozen=True)
class Concept:
    id: str
    slug: str
    name: str
    description: str = ""


@dataclass(frozen=True)
class PracticeItem:
    """One check question.

    There is no question bank: every item is written by the tutor for one
    learner at one moment, from the concept record and that learner's state.
    ``explanation_id`` points at the explanation it was written for, which is
    how an answer gets traced back to the approach that taught it.
    """

    id: str
    concept_id: str
    prompt: str
    answer: str
    difficulty: int
    explanation_id: Optional[str] = None

    def __post_init__(self) -> None:
        if not 1 <= self.difficulty <= 5:
            raise ValueError("difficulty must be between 1 and 5")


@dataclass
class Milestone:
    id: str
    roadmap_id: str
    title: str
    description: str
    phase: str
    position: int
    concept_ids: list[str] = field(default_factory=list)


@dataclass
class Roadmap:
    id: str
    goal_id: str
    version: int
    status: str
    milestones: list[Milestone] = field(default_factory=list)

    def concepts_in_order(self) -> list[str]:
        """Every concept the roadmap teaches, milestone by milestone."""
        ordered: list[str] = []
        for milestone in sorted(self.milestones, key=lambda m: m.position):
            ordered.extend(milestone.concept_ids)
        return ordered

    def is_active(self) -> bool:
        return self.status == RoadmapStatus.ACTIVE.value


@dataclass
class Goal:
    id: str
    learner_id: str
    statement: str
    status: str
    created_at: datetime


@dataclass
class Attempt:
    """One answer to one practice item.

    No concept id: it is determined by the practice item, and duplicating it
    would put the row outside third normal form.
    """

    id: str
    learner_id: str
    practice_item_id: str
    outcome: str
    response_text: str
    latency_ms: int
    attempted_at: datetime
    # How the answer was judged. ``grade`` is the number the judgement produced,
    # ``graded_by`` says who produced it, and ``feedback`` is what the learner
    # was told. A self-reported answer carries the score of the outcome it named.
    grade: Optional[float] = None
    graded_by: str = "self"
    feedback: str = ""


@dataclass(frozen=True)
class TeachingApproach:
    """One way of teaching, from the taxonomy the policy chooses over."""

    id: str
    code: str
    name: str
    description: str = ""


@dataclass
class Explanation:
    """A record of how one concept was taught to one learner.

    This is the row the teaching policy learns from: the approach, the depth it
    went to, why that choice was made, and the text that was actually shown.
    The check question written for it points back here, so a later attempt
    scores this choice rather than only the concept.
    """

    id: str
    learner_id: str
    concept_id: str
    approach_code: str
    depth: int
    rationale: str
    body: str
    created_at: datetime

    def __post_init__(self) -> None:
        if not 1 <= self.depth <= 5:
            raise ValueError("depth must be between 1 and 5")
        if not self.approach_code:
            raise ValueError("an explanation must record the approach it used")


@dataclass
class MasteryState:
    """The system's current estimate of how well a learner knows a concept."""

    learner_id: str
    concept_id: str
    score: float = 0.0
    evidence_count: int = 0
    last_attempt_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    def apply(
        self,
        *,
        outcome: Outcome,
        difficulty: int,
        at: datetime,
        model: "MasteryModel",
    ) -> float:
        """Fold one attempt into the estimate and return the new score."""
        self.score = model.next_score(
            current=self.score,
            evidence_count=self.evidence_count,
            outcome=outcome,
            difficulty=difficulty,
        )
        self.evidence_count += 1
        self.last_attempt_at = at
        self.updated_at = at
        return self.score

    @property
    def band(self) -> MasteryBand:
        return band_for(self.score, self.evidence_count)

    def is_mastered(self, threshold: float) -> bool:
        return self.evidence_count > 0 and self.score >= threshold


@dataclass
class ReviewCard:
    """When a concept is next worth revisiting for this learner."""

    learner_id: str
    concept_id: str
    due_at: datetime
    interval_days: float
    streak: int = 0
    lapses: int = 0

    def reschedule(
        self,
        *,
        outcome: Outcome,
        at: datetime,
        mastery: float,
        scheduler: "ReviewScheduler",
    ) -> None:
        """Move the card forward after an attempt."""
        interval = scheduler.next_interval(mastery=mastery, outcome=outcome)
        self.interval_days = interval
        self.due_at = scheduler.due_from(at, interval)
        if outcome is Outcome.CORRECT:
            self.streak += 1
        elif outcome is Outcome.INCORRECT:
            self.streak = 0
            self.lapses += 1

    def is_due(self, now: datetime) -> bool:
        return self.due_at <= now


@dataclass
class StudySession:
    id: str
    learner_id: str
    started_at: datetime
    ended_at: Optional[datetime] = None


@dataclass
class Turn:
    id: str
    session_id: str
    role: str
    content: str
    created_at: datetime

    @classmethod
    def of(cls, session_id: str, role: TurnRole, content: str, at: datetime, new_id: str) -> "Turn":
        text = content.strip()
        if not text:
            raise ValueError("a turn needs content")
        return cls(id=new_id, session_id=session_id, role=role.value, content=text, created_at=at)
