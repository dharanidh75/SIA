"""Contracts consumed by the domain, implemented by injected policies."""

from datetime import datetime
from typing import Protocol

from .value_objects import Outcome


class MasteryModel(Protocol):
    def next_score(
        self, *, current: float, evidence_count: int, outcome: Outcome, difficulty: int
    ) -> float:  # pragma: no cover - protocol
        ...


class ReviewScheduler(Protocol):
    def next_interval(
        self, *, mastery: float, outcome: Outcome
    ) -> float:  # pragma: no cover
        ...

    def due_from(
        self, at: datetime, interval_days: float
    ) -> datetime:  # pragma: no cover
        ...
