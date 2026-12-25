"""Review scheduling: when a concept is worth revisiting.

The interval is a function of mastery rather than of a per-card ease factor, so
the schedule and the estimate can never disagree: a concept the learner clearly
knows comes back in weeks, one they are shaky on comes back tomorrow.

``base_days * 2 ** (growth * mastery)`` with growth 4 gives:

    mastery 0.00 -> 1 day      mastery 0.50 -> 4 days
    mastery 0.25 -> 2 days     mastery 0.75 -> 8 days
    mastery 1.00 -> 16 days    (capped at ``max_days``)

A wrong answer collapses the interval to ``base_days`` (one day) whatever the
mastery says, because recall failure is the strongest evidence available.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Protocol

from sia.models.value_objects import Outcome


class ReviewScheduler(Protocol):
    def next_interval(self, *, mastery: float, outcome: Outcome) -> float:  # pragma: no cover
        ...

    def due_from(self, at: datetime, interval_days: float) -> datetime:  # pragma: no cover
        ...


class MasteryIntervalScheduler:
    def __init__(
        self, *, base_days: float = 1.0, max_days: float = 60.0, growth: float = 4.0
    ) -> None:
        if base_days <= 0:
            raise ValueError("base_days must be positive")
        if max_days < base_days:
            raise ValueError("max_days cannot be smaller than base_days")
        self.base_days = base_days
        self.max_days = max_days
        self.growth = growth

    def next_interval(self, *, mastery: float, outcome: Outcome) -> float:
        if not 0.0 <= mastery <= 1.0:
            raise ValueError("mastery must be within [0, 1]")

        if outcome is Outcome.INCORRECT:
            return self.base_days

        interval = self.base_days * (2 ** (self.growth * mastery))
        if outcome is Outcome.PARTIAL:
            interval *= 0.5
        return round(min(self.max_days, max(self.base_days, interval)), 2)

    def due_from(self, at: datetime, interval_days: float) -> datetime:
        return at + timedelta(days=interval_days)
