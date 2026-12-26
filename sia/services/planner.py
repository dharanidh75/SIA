"""The adaptive planner: which practice item to serve next, and why.

Priority order, highest first:

1. ``due_review``  - a card whose due date has passed. Lowest mastery first,
   then the card that has been waiting longest. Forgetting is urgent.
2. ``frontier``    - a concept whose prerequisites are all at or above the
   prerequisite threshold and which is not yet at the mastery threshold.
   Concepts the learner has already started come first, then lowest mastery.
   Finishing a topic before opening the next one is deliberate: ordering the
   frontier by mastery alone would hand a beginner a different topic every
   time, because every untouched concept scores 0.0 and any attempt lifts one
   above the rest.
3. ``maintenance`` - the lowest-mastery concept overall, used when nothing is
   due and nothing is on the frontier (for example, everything is mastered and
   the next review is days away).

The planner chooses a *concept*. Which question to ask about it is a separate
decision: an unanswered question the tutor already wrote is reused, and when
there is none the tutor writes one (see ``services/tutoring.py``). There is no
question bank, so a concept with no questions yet is still a candidate and the
decision comes back with ``item=None``.

Ties are broken by concept slug, then item id, so the same inputs always
produce the same decision. That is what makes the policy testable.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Mapping, Optional, Sequence

from sia.models.entities import Concept, MasteryState, PracticeItem, ReviewCard


@dataclass(frozen=True)
class PracticeDecision:
    concept: Concept
    item: Optional[PracticeItem]
    reason: str          # due_review | frontier | maintenance
    mastery: float
    due_at: Optional[datetime] = None
    evidence_count: int = 0

    def with_item(self, item: Optional[PracticeItem]) -> "PracticeDecision":
        return PracticeDecision(
            concept=self.concept,
            item=item,
            reason=self.reason,
            mastery=self.mastery,
            due_at=self.due_at,
            evidence_count=self.evidence_count,
        )


class AdaptivePlanner:
    def __init__(
        self, *, prerequisite_threshold: float = 0.60, mastery_threshold: float = 0.80
    ) -> None:
        self.prerequisite_threshold = prerequisite_threshold
        self.mastery_threshold = mastery_threshold

    def choose(
        self,
        *,
        concepts: Mapping[str, Concept],
        roadmap_concept_ids: Sequence[str],
        mastery: Mapping[str, MasteryState],
        cards: Mapping[str, ReviewCard],
        items_by_concept: Mapping[str, Sequence[PracticeItem]],
        prerequisites: Mapping[str, set[str]],
        attempt_counts: Mapping[str, int],
        now: datetime,
    ) -> Optional[PracticeDecision]:
        candidates = [
            concepts[cid]
            for cid in dict.fromkeys(roadmap_concept_ids)
            if cid in concepts
        ]
        if not candidates:
            return None

        def score_of(concept: Concept) -> float:
            state = mastery.get(concept.id)
            return state.score if state else 0.0

        def ready(concept: Concept) -> bool:
            for prereq_id in prerequisites.get(concept.id, set()):
                state = mastery.get(prereq_id)
                if state is None or state.score < self.prerequisite_threshold:
                    return False
            return True

        due = [
            concept
            for concept in candidates
            if concept.id in cards and cards[concept.id].is_due(now)
        ]
        due.sort(key=lambda c: (score_of(c), cards[c.id].due_at, c.slug))
        if due:
            return self._decide(
                due[0], "due_review", score_of(due[0]),
                cards[due[0].id].due_at, mastery, items_by_concept, attempt_counts,
            )

        frontier = [
            concept
            for concept in candidates
            if ready(concept)
            and not (
                mastery.get(concept.id)
                and mastery[concept.id].is_mastered(self.mastery_threshold)
            )
        ]
        def started(concept: Concept) -> int:
            state = mastery.get(concept.id)
            return 0 if state and state.evidence_count > 0 else 1

        frontier.sort(key=lambda c: (started(c), score_of(c), c.slug))
        if frontier:
            return self._decide(
                frontier[0], "frontier", score_of(frontier[0]), None,
                mastery, items_by_concept, attempt_counts,
            )

        every = sorted(candidates, key=lambda c: (score_of(c), c.slug))
        return self._decide(
            every[0], "maintenance", score_of(every[0]), None,
            mastery, items_by_concept, attempt_counts,
        )

    # -- helpers -----------------------------------------------------------

    def _decide(
        self,
        concept: Concept,
        reason: str,
        score: float,
        due_at: Optional[datetime],
        mastery: Mapping[str, MasteryState],
        items_by_concept: Mapping[str, Sequence[PracticeItem]],
        attempt_counts: Mapping[str, int],
    ) -> PracticeDecision:
        state = mastery.get(concept.id)
        return PracticeDecision(
            concept=concept,
            item=self._pick_item(items_by_concept.get(concept.id, ()), attempt_counts),
            reason=reason,
            mastery=score,
            due_at=due_at,
            evidence_count=state.evidence_count if state else 0,
        )

    @staticmethod
    def _pick_item(
        items: Sequence[PracticeItem], attempt_counts: Mapping[str, int]
    ) -> Optional[PracticeItem]:
        """Fewest attempts first, then easiest, then id - deterministic.

        ``None`` means the tutor has not written a question for this concept yet;
        the caller asks it to write one.
        """
        if not items:
            return None
        return sorted(
            items,
            key=lambda item: (attempt_counts.get(item.id, 0), item.difficulty, item.id),
        )[0]
