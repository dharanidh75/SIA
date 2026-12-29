from __future__ import annotations

from typing import Optional

from sqlalchemy import func, select

from sia.models.entities import (
    Explanation,
    StudySession,
    TeachingApproach,
    Turn,
)
from sia.models.orm import (
    ExplanationRow,
    StudySessionRow,
    TeachingApproachRow,
    TurnRow,
)

from .repository_base import Repository


class TeachingApproachRepository(Repository):
    def add(self, approach: TeachingApproach) -> TeachingApproach:
        self.session.add(
            TeachingApproachRow(
                id=approach.id,
                code=approach.code,
                name=approach.name,
                description=approach.description,
            )
        )
        self.session.flush()
        return approach

    def get_by_code(self, code: str) -> Optional[TeachingApproach]:
        row = self.session.scalar(
            select(TeachingApproachRow).where(TeachingApproachRow.code == code)
        )
        return _teaching_approach(row) if row else None

    def all(self) -> list[TeachingApproach]:
        rows = self.session.scalars(
            select(TeachingApproachRow).order_by(TeachingApproachRow.code)
        ).all()
        return [_teaching_approach(row) for row in rows]

    def count(self) -> int:
        return int(
            self.session.scalar(select(func.count()).select_from(TeachingApproachRow))
            or 0
        )


class ExplanationRepository(Repository):
    def add(self, explanation: Explanation) -> Explanation:
        approach = self.session.scalar(
            select(TeachingApproachRow).where(
                TeachingApproachRow.code == explanation.approach_code
            )
        )
        if approach is None:
            raise LookupError(
                f"teaching approach {explanation.approach_code!r} is not in the catalog"
            )
        self.session.add(
            ExplanationRow(
                id=explanation.id,
                learner_id=explanation.learner_id,
                concept_id=explanation.concept_id,
                approach_id=approach.id,
                depth=explanation.depth,
                rationale=explanation.rationale,
                body=explanation.body,
                created_at=explanation.created_at,
            )
        )
        self.session.flush()
        return explanation

    def get(self, explanation_id: str) -> Optional[Explanation]:
        row = self.session.get(ExplanationRow, explanation_id)
        return self._hydrate(row) if row else None

    def latest_for(self, learner_id: str, concept_id: str) -> Optional[Explanation]:
        row = self.session.scalar(
            select(ExplanationRow)
            .where(
                ExplanationRow.learner_id == learner_id,
                ExplanationRow.concept_id == concept_id,
            )
            .order_by(ExplanationRow.created_at.desc(), ExplanationRow.id.desc())
            .limit(1)
        )
        return self._hydrate(row) if row else None

    def count(self) -> int:
        return int(
            self.session.scalar(select(func.count()).select_from(ExplanationRow)) or 0
        )

    def count_for_learner(self, learner_id: str) -> int:
        return int(
            self.session.scalar(
                select(func.count())
                .select_from(ExplanationRow)
                .where(ExplanationRow.learner_id == learner_id)
            )
            or 0
        )

    def _hydrate(self, row: ExplanationRow) -> Explanation:
        approach = self.session.get(TeachingApproachRow, row.approach_id)
        return Explanation(
            id=row.id,
            learner_id=row.learner_id,
            concept_id=row.concept_id,
            approach_code=approach.code if approach else "",
            depth=row.depth,
            rationale=row.rationale,
            body=row.body,
            created_at=row.created_at,
        )


class StudySessionRepository(Repository):
    def __init__(self, session, accounts=None):
        super().__init__(session)
        self.accounts = accounts

    def add(self, session: StudySession) -> StudySession:
        self.session.add(
            StudySessionRow(
                id=session.id,
                learner_id=session.learner_id,
                started_at=session.started_at,
                ended_at=session.ended_at,
            )
        )
        self.session.flush()
        return session

    def get(self, session_id: str) -> Optional[StudySession]:
        row = self.session.get(StudySessionRow, session_id)
        if self.accounts and self.accounts.subject:
            self.accounts.require(row.learner_id if row else None)
        return _study_session(row) if row else None

    def add_turn(self, turn: Turn) -> Turn:
        self.session.add(
            TurnRow(
                id=turn.id,
                session_id=turn.session_id,
                role=turn.role,
                content=turn.content,
                created_at=turn.created_at,
            )
        )
        self.session.flush()
        return turn

    def turns(self, session_id: str) -> list[Turn]:
        rows = self.session.scalars(
            select(TurnRow)
            .where(TurnRow.session_id == session_id)
            .order_by(TurnRow.created_at, TurnRow.id)
        ).all()
        return [_turn(row) for row in rows]


def _teaching_approach(row: TeachingApproachRow) -> TeachingApproach:
    return TeachingApproach(
        id=row.id, code=row.code, name=row.name, description=row.description
    )


def _study_session(row: StudySessionRow) -> StudySession:
    return StudySession(
        id=row.id,
        learner_id=row.learner_id,
        started_at=row.started_at,
        ended_at=row.ended_at,
    )


def _turn(row: TurnRow) -> Turn:
    return Turn(
        id=row.id,
        session_id=row.session_id,
        role=row.role,
        content=row.content,
        created_at=row.created_at,
    )
