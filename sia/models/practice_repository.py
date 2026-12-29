from __future__ import annotations

from typing import Optional, Sequence

from sqlalchemy import case, func, select

from sia.models.entities import (
    Attempt,
    MasteryState,
    PracticeItem,
    ReviewCard,
)
from sia.models.orm import (
    AttemptRow,
    ExplanationRow,
    MasteryStateRow,
    PracticeItemRow,
    ReviewCardRow,
    TeachingApproachRow,
)
from sia.models.value_objects import utcnow

from .repository_base import Repository, _created_at_of


class PracticeItemRepository(Repository):
    def count(self, learner_id=None):
        stmt = select(func.count()).select_from(PracticeItemRow)
        if learner_id is not None:
            stmt = stmt.where(self._visible(learner_id))
        return self.session.scalar(stmt)

    @staticmethod
    def _visible(learner_id):
        owned = select(ExplanationRow.id).where(ExplanationRow.learner_id == learner_id)
        return PracticeItemRow.explanation_id.is_(
            None
        ) | PracticeItemRow.explanation_id.in_(owned)

    def add(self, item: PracticeItem) -> PracticeItem:
        self.session.add(
            PracticeItemRow(
                id=item.id,
                concept_id=item.concept_id,
                prompt=item.prompt,
                answer=item.answer,
                difficulty=item.difficulty,
                created_at=_created_at_of(item),
                explanation_id=item.explanation_id,
            )
        )
        self.session.flush()
        return item

    def unanswered_for_concept(
        self, learner_id: str, concept_id: str
    ) -> list[PracticeItem]:
        """Questions this learner has not answered yet. Empty means: write a new one."""
        answered = select(AttemptRow.practice_item_id).where(
            AttemptRow.learner_id == learner_id
        )
        rows = self.session.scalars(
            select(PracticeItemRow)
            .where(
                PracticeItemRow.concept_id == concept_id,
                PracticeItemRow.id.not_in(answered),
                self._visible(learner_id),
            )
            .order_by(PracticeItemRow.created_at, PracticeItemRow.id)
        ).all()
        return [_practice_item(row) for row in rows]

    def get(self, item_id: str, learner_id: str) -> Optional[PracticeItem]:
        row = self.session.scalar(
            select(PracticeItemRow).where(
                PracticeItemRow.id == item_id, self._visible(learner_id)
            )
        )
        return _practice_item(row) if row else None

    def items_for_concept(self, concept_id: str, learner_id: str) -> list[PracticeItem]:
        rows = self.session.scalars(
            select(PracticeItemRow)
            .where(PracticeItemRow.concept_id == concept_id, self._visible(learner_id))
            .order_by(PracticeItemRow.difficulty, PracticeItemRow.id)
        ).all()
        return [_practice_item(row) for row in rows]

    def grouped_for_concepts(
        self, concept_ids: Sequence[str], learner_id: str
    ) -> dict[str, list[PracticeItem]]:
        ids = list(dict.fromkeys(concept_ids))
        if not ids:
            return {}
        rows = self.session.scalars(
            select(PracticeItemRow)
            .where(PracticeItemRow.concept_id.in_(ids), self._visible(learner_id))
            .order_by(
                PracticeItemRow.concept_id,
                PracticeItemRow.difficulty,
                PracticeItemRow.id,
            )
        ).all()
        grouped: dict[str, list[PracticeItem]] = {}
        for row in rows:
            grouped.setdefault(row.concept_id, []).append(_practice_item(row))
        return grouped

    def attempt_counts(self, learner_id: str) -> dict[str, int]:
        rows = self.session.execute(
            select(AttemptRow.practice_item_id, func.count())
            .where(AttemptRow.learner_id == learner_id)
            .group_by(AttemptRow.practice_item_id)
        ).all()
        return {item_id: int(count) for item_id, count in rows}


class AttemptRepository(Repository):
    def add(self, attempt: Attempt) -> Attempt:
        self.session.add(
            AttemptRow(
                id=attempt.id,
                learner_id=attempt.learner_id,
                practice_item_id=attempt.practice_item_id,
                outcome=attempt.outcome,
                response_text=attempt.response_text,
                latency_ms=attempt.latency_ms,
                attempted_at=attempt.attempted_at,
                grade=attempt.grade,
                graded_by=attempt.graded_by,
                feedback=attempt.feedback,
            )
        )
        self.session.flush()
        return attempt

    def approach_totals(
        self, learner_id: str, *, concept_ids: Optional[Sequence[str]] = None
    ) -> dict[str, tuple[int, float]]:
        """Answers grouped by the teaching approach that produced the question.

        Returns ``{approach_code: (attempts, total_score)}``. The score is the
        grade the answer was given, or the value of its outcome when the answer
        was self-reported. Concepts can be narrowed (the policy asks for the
        phase the learner is in first, then falls back to everything).
        """
        score = func.coalesce(
            AttemptRow.grade,
            case(
                (AttemptRow.outcome == "correct", 1.0),
                (AttemptRow.outcome == "partial", 0.55),
                else_=0.0,
            ),
        )
        query = (
            select(TeachingApproachRow.code, func.count(), func.sum(score))
            .select_from(AttemptRow)
            .join(PracticeItemRow, PracticeItemRow.id == AttemptRow.practice_item_id)
            .join(ExplanationRow, ExplanationRow.id == PracticeItemRow.explanation_id)
            .join(
                TeachingApproachRow,
                TeachingApproachRow.id == ExplanationRow.approach_id,
            )
            .where(AttemptRow.learner_id == learner_id)
        )
        if concept_ids is not None:
            ids = list(dict.fromkeys(concept_ids))
            if not ids:
                return {}
            query = query.where(ExplanationRow.concept_id.in_(ids))
        query = query.group_by(TeachingApproachRow.code)
        return {
            code: (int(count), float(total or 0.0))
            for code, count, total in self.session.execute(query).all()
        }

    def list_for_learner(self, learner_id: str, *, limit: int = 50) -> list[Attempt]:
        rows = self.session.scalars(
            select(AttemptRow)
            .where(AttemptRow.learner_id == learner_id)
            .order_by(AttemptRow.attempted_at.desc())
            .limit(limit)
        ).all()
        return [_attempt(row) for row in rows]

    def count_for_learner(self, learner_id: str) -> int:
        return int(
            self.session.scalar(
                select(func.count())
                .select_from(AttemptRow)
                .where(AttemptRow.learner_id == learner_id)
            )
            or 0
        )


class MasteryRepository(Repository):
    def get(self, learner_id: str, concept_id: str) -> Optional[MasteryState]:
        row = self.session.get(MasteryStateRow, (learner_id, concept_id))
        return _mastery(row) if row else None

    def get_map(self, learner_id: str) -> dict[str, MasteryState]:
        rows = self.session.scalars(
            select(MasteryStateRow).where(MasteryStateRow.learner_id == learner_id)
        ).all()
        return {row.concept_id: _mastery(row) for row in rows}

    def save(self, state: MasteryState) -> MasteryState:
        row = self.session.get(MasteryStateRow, (state.learner_id, state.concept_id))
        if row is None:
            row = MasteryStateRow(
                learner_id=state.learner_id, concept_id=state.concept_id
            )
            self.session.add(row)
        row.score = state.score
        row.evidence_count = state.evidence_count
        row.last_attempt_at = state.last_attempt_at
        row.updated_at = state.updated_at or state.last_attempt_at or utcnow()
        self.session.flush()
        return state


class ReviewRepository(Repository):
    def get_map(self, learner_id: str) -> dict[str, ReviewCard]:
        rows = self.session.scalars(
            select(ReviewCardRow).where(ReviewCardRow.learner_id == learner_id)
        ).all()
        return {row.concept_id: _review_card(row) for row in rows}

    def save(self, card: ReviewCard) -> ReviewCard:
        row = self.session.get(ReviewCardRow, (card.learner_id, card.concept_id))
        if row is None:
            row = ReviewCardRow(learner_id=card.learner_id, concept_id=card.concept_id)
            self.session.add(row)
        row.due_at = card.due_at
        row.interval_days = card.interval_days
        row.streak = card.streak
        row.lapses = card.lapses
        self.session.flush()
        return card


def _practice_item(row: PracticeItemRow) -> PracticeItem:
    return PracticeItem(
        id=row.id,
        concept_id=row.concept_id,
        prompt=row.prompt,
        answer=row.answer,
        difficulty=row.difficulty,
        explanation_id=row.explanation_id,
    )


def _attempt(row: AttemptRow) -> Attempt:
    return Attempt(
        id=row.id,
        learner_id=row.learner_id,
        practice_item_id=row.practice_item_id,
        outcome=row.outcome,
        response_text=row.response_text,
        latency_ms=row.latency_ms,
        attempted_at=row.attempted_at,
        grade=row.grade,
        graded_by=row.graded_by,
        feedback=row.feedback,
    )


def _mastery(row: MasteryStateRow) -> MasteryState:
    return MasteryState(
        learner_id=row.learner_id,
        concept_id=row.concept_id,
        score=row.score,
        evidence_count=row.evidence_count,
        last_attempt_at=row.last_attempt_at,
        updated_at=row.updated_at,
    )


def _review_card(row: ReviewCardRow) -> ReviewCard:
    return ReviewCard(
        learner_id=row.learner_id,
        concept_id=row.concept_id,
        due_at=row.due_at,
        interval_days=row.interval_days,
        streak=row.streak,
        lapses=row.lapses,
    )
