"""The teaching policy: how this learner is best taught, learned from evidence.

Mastery decides *what* to teach next. This decides *how*, and it is the second
thing the system learns. Every explanation records the approach it used and how
deep it went; the answer to the question written for that explanation scores
that choice. Over a few sessions an approach that works on this learner rises
and one that keeps failing is dropped.

The rule is deliberately small enough to argue with:

* Each approach carries a smoothed mean score, ``(total + prior*w) / (n + w)``,
  with prior 0.5 and weight 2. Untried approaches therefore sit at 0.5, one bad
  answer drags an approach to 0.40, and one good answer lifts it to 0.67.
* The highest smoothed mean wins. Ties go to the approach with fewer attempts,
  which is what makes it explore instead of repeating the first thing it tried.
* Depth follows the mastery band, not the score: a learner who has never seen
  the concept gets one plain sentence, a mastered one gets the edge cases.

The policy is a pure function of (approach totals, band). That is why it can be
tested without a model, a database or a network.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Sequence

from sia.models.entities import Concept
from sia.models.value_objects import MasteryBand, TeachingApproach


@dataclass(frozen=True)
class ApproachSpec:
    """One way of teaching, and what the tutor should do when it picks it."""

    code: str
    name: str
    instruction: str      # goes into the tutor's prompt
    signature: str        # how you recognise an answer taught this way


APPROACH_CATALOG: tuple[ApproachSpec, ...] = (
    ApproachSpec(
        code=TeachingApproach.DEFINITION.value,
        name="Definition",
        instruction=(
            "State precisely what it is, then one sentence on the problem it "
            "exists to solve. No example yet."
        ),
        signature="can restate the idea in their own words",
    ),
    ApproachSpec(
        code=TeachingApproach.WORKED_EXAMPLE.value,
        name="Worked example",
        instruction=(
            "Take one concrete case and walk it end to end, naming each step. "
            "Use the smallest case that still shows the whole thing."
        ),
        signature="can follow a case through",
    ),
    ApproachSpec(
        code=TeachingApproach.ANALOGY.value,
        name="Analogy",
        instruction=(
            "Map it onto something a student already knows, then say exactly "
            "where the analogy stops being true."
        ),
        signature="can transfer the idea from another domain",
    ),
    ApproachSpec(
        code=TeachingApproach.CODE.value,
        name="Code",
        instruction=(
            "Show the smallest program that exhibits it, then read the output "
            "line by line. Keep it runnable in one file."
        ),
        signature="can read and write it as code",
    ),
    ApproachSpec(
        code=TeachingApproach.COUNTER_EXAMPLE.value,
        name="Counter-example",
        instruction=(
            "Show a case where it fails, or where the obvious rule gives the "
            "wrong answer, and explain why the failure happens."
        ),
        signature="can spot when it does not apply",
    ),
    ApproachSpec(
        code=TeachingApproach.SOCRATIC.value,
        name="Question chain",
        instruction=(
            "Do not state the rule. Ask two or three short questions that lead "
            "the learner to state it themselves, then confirm or correct them."
        ),
        signature="can derive it rather than recall it",
    ),
)

BY_CODE: dict[str, ApproachSpec] = {spec.code: spec for spec in APPROACH_CATALOG}

DEPTH_BY_BAND: dict[MasteryBand, int] = {
    MasteryBand.UNSEEN: 1,
    MasteryBand.NOVICE: 2,
    MasteryBand.DEVELOPING: 3,
    MasteryBand.PROFICIENT: 4,
    MasteryBand.MASTERED: 5,
}

DEPTH_TEXT: dict[int, str] = {
    1: "one plain sentence, no jargon",
    2: "a short explanation with one example",
    3: "a full explanation with an example and the common mistake",
    4: "the mechanism underneath, plus an edge case",
    5: "internals and the cases where the simple version breaks",
}

_PHASES = ("foundational", "intermediate", "advanced")


def phase_of(concept: Concept) -> str:
    """The curriculum phase a concept belongs to, from the seed catalog prefix."""
    lowered = (concept.description or "").lower()
    for phase in _PHASES:
        if lowered.startswith(phase):
            return phase
    return "foundational"


def approach_name(code: str) -> str:
    spec = BY_CODE.get(code)
    return spec.name if spec else code


@dataclass(frozen=True)
class ApproachStat:
    """One approach's record for one learner."""

    code: str
    name: str
    attempts: int
    total_score: float
    mean_score: float
    smoothed: float


@dataclass(frozen=True)
class TeachingChoice:
    approach: str
    approach_name: str
    depth: int
    rationale: str
    stats: tuple[ApproachStat, ...] = field(default_factory=tuple)


class TeachingPolicy:
    """Pick the approach with the best record, exploring the untried ones."""

    def __init__(self, *, prior: float = 0.5, prior_weight: float = 2.0) -> None:
        if not 0.0 <= prior <= 1.0:
            raise ValueError("prior must be within [0, 1]")
        if prior_weight <= 0:
            raise ValueError("prior_weight must be positive")
        self.prior = prior
        self.prior_weight = prior_weight

    # -- scoring -----------------------------------------------------------

    def smoothed(self, *, attempts: int, total_score: float) -> float:
        return round(
            (total_score + self.prior * self.prior_weight) / (attempts + self.prior_weight),
            4,
        )

    def stats(self, totals: Mapping[str, tuple[int, float]]) -> tuple[ApproachStat, ...]:
        """Every approach in the catalog, with this learner's record for it."""
        rows: list[ApproachStat] = []
        for spec in APPROACH_CATALOG:
            attempts, total = totals.get(spec.code, (0, 0.0))
            rows.append(
                ApproachStat(
                    code=spec.code,
                    name=spec.name,
                    attempts=attempts,
                    total_score=round(total, 4),
                    mean_score=round(total / attempts, 4) if attempts else 0.0,
                    smoothed=self.smoothed(attempts=attempts, total_score=total),
                )
            )
        return tuple(rows)

    # -- choosing ----------------------------------------------------------

    def choose(
        self, *, totals: Mapping[str, tuple[int, float]], band: MasteryBand
    ) -> TeachingChoice:
        stats = self.stats(totals)
        order = {spec.code: index for index, spec in enumerate(APPROACH_CATALOG)}
        ranked = sorted(
            stats, key=lambda row: (-row.smoothed, row.attempts, order[row.code])
        )
        best = ranked[0]
        tried = [row for row in stats if row.attempts]
        return TeachingChoice(
            approach=best.code,
            approach_name=best.name,
            depth=self.depth_for(band),
            rationale=self._rationale(best, tried),
            stats=stats,
        )

    def depth_for(self, band: MasteryBand) -> int:
        return DEPTH_BY_BAND.get(band, 1)

    def _rationale(self, best: ApproachStat, tried: Sequence[ApproachStat]) -> str:
        if not tried:
            return (
                f"Nothing has been tried on you yet, so this starts with "
                f"{best.name.lower()} and switches if your answer is weak."
            )
        if best.attempts == 0:
            return (
                f"{best.name} is the one approach with no evidence on you yet, "
                f"so this is where it explores next."
            )
        if best.mean_score < self.prior:
            return (
                f"Every approach tried on you is still under {self.prior:.2f}; "
                f"{best.name.lower()} is the least bad of {len(tried)} "
                f"(mean {best.mean_score:.2f} over {best.attempts})."
            )
        return (
            f"{best.name} has the best record on you so far: mean "
            f"{best.mean_score:.2f} over {best.attempts} "
            f"{'answer' if best.attempts == 1 else 'answers'}."
        )

    # -- reading -----------------------------------------------------------

    def describe(self, code: str, depth: int) -> str:
        spec = BY_CODE.get(code)
        name = spec.name if spec else code
        return f"{name}, depth {depth} ({DEPTH_TEXT.get(depth, 'as deep as it goes')})"


def scoped_totals(
    *,
    phase_totals: Mapping[str, tuple[int, float]],
    all_totals: Mapping[str, tuple[int, float]],
) -> tuple[Mapping[str, tuple[int, float]], str]:
    """Prefer the learner's record on this phase, fall back to everything.

    A learner who takes HTTP from worked examples has said something about
    systems concepts, not necessarily about normalisation. The phase scope is
    the smallest one that still has evidence; with none, the policy explores.
    """
    if sum(count for count, _ in phase_totals.values()) > 0:
        return phase_totals, "phase"
    if sum(count for count, _ in all_totals.values()) > 0:
        return all_totals, "all"
    return {}, "none"
