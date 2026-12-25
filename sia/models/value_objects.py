"""Small immutable values shared by the domain: enums, bands, clock helpers."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum


def utcnow() -> datetime:
    """Naive UTC now. The database stores naive UTC text everywhere."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Outcome(str, Enum):
    """How an attempt went. Mirrors the CHECK constraint on attempts.outcome."""

    CORRECT = "correct"
    PARTIAL = "partial"
    INCORRECT = "incorrect"

    @classmethod
    def parse(cls, raw: str) -> "Outcome":
        try:
            return cls(str(raw).strip().lower())
        except ValueError as exc:
            allowed = ", ".join(item.value for item in cls)
            raise ValueError(f"outcome must be one of: {allowed}") from exc


class MasteryBand(str, Enum):
    UNSEEN = "unseen"
    NOVICE = "novice"
    DEVELOPING = "developing"
    PROFICIENT = "proficient"
    MASTERED = "mastered"


def band_for(score: float, evidence_count: int = 1) -> MasteryBand:
    """Bucket a mastery score.

    A score of 0.0 with no evidence is UNSEEN rather than NOVICE: "we have not
    asked" and "they got it wrong" are different states and the API says so.
    """
    if evidence_count == 0:
        return MasteryBand.UNSEEN
    if score < 0.35:
        return MasteryBand.NOVICE
    if score < 0.60:
        return MasteryBand.DEVELOPING
    if score < 0.80:
        return MasteryBand.PROFICIENT
    return MasteryBand.MASTERED


class Phase(str, Enum):
    FOUNDATIONAL = "foundational"
    INTERMEDIATE = "intermediate"
    ADVANCED = "advanced"


class GoalStatus(str, Enum):
    DRAFT = "draft"
    ACTIVE = "active"
    COMPLETED = "completed"
    ABANDONED = "abandoned"


class RoadmapStatus(str, Enum):
    DRAFT = "draft"
    ACTIVE = "active"
    COMPLETED = "completed"


class TurnRole(str, Enum):
    LEARNER = "learner"
    TUTOR = "tutor"


def new_id() -> str:
    """A fresh identifier for a new entity."""
    import uuid

    return str(uuid.uuid4())
