"""The mastery model: how one answer changes the estimate of what is known.

The estimate is an evidence-weighted moving average. Two properties matter:

* The learning rate falls as ``1 / (n + 2)``: the first answer moves the
  estimate by 0.50, the fifth by 0.14, the twentieth by 0.045. Early answers
  dominate, later ones refine.
* The step is weighted by item difficulty, so a correct answer on a hard item
  is worth more than the same answer on an easy one, and a wrong answer on an
  easy item costs more than a wrong answer on a hard one.

The result is clamped to [0, 1] and rounded to four decimals so the value the
API returns is exactly the value that was stored.
"""

from __future__ import annotations

from typing import Protocol

from sia.models.value_objects import Outcome


class MasteryModel(Protocol):
    def next_score(
        self, *, current: float, evidence_count: int, outcome: Outcome, difficulty: int
    ) -> float:  # pragma: no cover - protocol
        ...


class EwmaMasteryModel:
    """Difficulty-weighted moving average. Deterministic, no randomness."""

    OUTCOME_TARGET = {
        Outcome.CORRECT: 1.0,
        Outcome.PARTIAL: 0.55,
        Outcome.INCORRECT: 0.0,
    }

    # Multiplier applied to the learning rate for a correct answer. A hard item
    # (5) moves the estimate 1.5x as far as a middling one.
    CORRECT_STEP = {1: 0.80, 2: 0.90, 3: 1.00, 4: 1.10, 5: 1.20}

    # Multiplier applied to the learning rate for a wrong answer. Missing an
    # easy item is a stronger signal than missing a hard one.
    INCORRECT_STEP = {1: 1.30, 2: 1.20, 3: 1.10, 4: 1.00, 5: 0.90}

    def __init__(self, *, alpha_floor: float = 0.08, alpha_ceiling: float = 0.60) -> None:
        if not 0 < alpha_floor <= alpha_ceiling <= 1:
            raise ValueError("need 0 < alpha_floor <= alpha_ceiling <= 1")
        self.alpha_floor = alpha_floor
        self.alpha_ceiling = alpha_ceiling

    def learning_rate(self, evidence_count: int) -> float:
        if evidence_count < 0:
            raise ValueError("evidence_count cannot be negative")
        return max(self.alpha_floor, 1.0 / (evidence_count + 2))

    def next_score(
        self, *, current: float, evidence_count: int, outcome: Outcome, difficulty: int
    ) -> float:
        if not 0.0 <= current <= 1.0:
            raise ValueError("current mastery must be within [0, 1]")
        if not 1 <= difficulty <= 5:
            raise ValueError("difficulty must be between 1 and 5")

        rate = self.learning_rate(evidence_count)
        if outcome is Outcome.CORRECT:
            rate *= self.CORRECT_STEP[difficulty]
        elif outcome is Outcome.INCORRECT:
            rate *= self.INCORRECT_STEP[difficulty]
        rate = min(self.alpha_ceiling, rate)

        target = self.OUTCOME_TARGET[outcome]
        updated = current + rate * (target - current)
        return round(min(1.0, max(0.0, updated)), 4)
