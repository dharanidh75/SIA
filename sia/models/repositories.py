"""Repositories: the only layer that reads or writes the database.

Each repository maps rows to entities and back. Controllers and services never
see a SQLAlchemy row, so persistence can change without touching the policy,
and the policy can be tested against fake repositories.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional, Sequence

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from sia.models.entities import (
    Attempt,
    Concept,
    Explanation,
    Goal,
    Learner,
    MasteryState,
    Milestone,
    PracticeItem,
    ReviewCard,
    Roadmap,
    StudySession,
    TeachingApproach,
    Turn,
)
from sia.models.value_objects import utcnow
from sia.models.orm import (
    AttemptRow,
    ConceptPrerequisiteRow,
    ConceptRow,
    ExplanationRow,
    GoalRow,
    LearnerRow,
    MasteryStateRow,
    MilestoneConceptRow,
    MilestoneRow,
    PracticeItemRow,
    ReviewCardRow,
    RoadmapRow,
    StudySessionRow,
    TeachingApproachRow,
    TurnRow,
)


class Repository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def flush(self) -> None:
        self.session.flush()


class LearnerRepository(Repository):
    def add(self, learner: Learner) -> Learner:
        self.session.add(
            LearnerRow(id=learner.id, handle=learner.handle, created_at=learner.created_at)
        )
        self.session.flush()
        return learner

    def get(self, learner_id: str) -> Optional[Learner]:
        row = self.session.get(LearnerRow, learner_id)
        return _learner(row) if row else None

    def get_by_handle(self, handle: str) -> Optional[Learner]:
        row = self.session.scalar(select(LearnerRow).where(LearnerRow.handle == handle))
        return _learner(row) if row else None

    def count(self) -> int:
        return int(self.session.scalar(select(func.count()).select_from(LearnerRow)) or 0)


class ConceptRepository(Repository):
    def add(self, concept: Concept) -> Concept:
        self.session.add(
            ConceptRow(
                id=concept.id,
                slug=concept.slug,
                name=concept.name,
                description=concept.description,
            )
        )
        self.session.flush()
        return concept

    def get(self, concept_id: str) -> Optional[Concept]:
        row = self.session.get(ConceptRow, concept_id)
        return _concept(row) if row else None

    def get_by_slug(self, slug: str) -> Optional[Concept]:
        row = self.session.scalar(select(ConceptRow).where(ConceptRow.slug == slug))
        return _concept(row) if row else None

    def all(self) -> list[Concept]:
        rows = self.session.scalars(select(ConceptRow).order_by(ConceptRow.slug)).all()
        return [_concept(row) for row in rows]

    def by_ids(self, concept_ids: Iterable[str]) -> dict[str, Concept]:
        ids = list(dict.fromkeys(concept_ids))
        if not ids:
            return {}
        rows = self.session.scalars(select(ConceptRow).where(ConceptRow.id.in_(ids))).all()
        return {row.id: _concept(row) for row in rows}

    def add_prerequisite(self, concept_id: str, prerequisite_id: str) -> None:
        self.session.add(
            ConceptPrerequisiteRow(concept_id=concept_id, prerequisite_id=prerequisite_id)
        )
        self.session.flush()

    def prerequisites(self) -> dict[str, set[str]]:
        graph: dict[str, set[str]] = {}
        for row in self.session.scalars(select(ConceptPrerequisiteRow)).all():
            graph.setdefault(row.concept_id, set()).add(row.prerequisite_id)
        return graph


class GoalRepository(Repository):
    def add(self, goal: Goal) -> Goal:
        self.session.add(
            GoalRow(
                id=goal.id,
                learner_id=goal.learner_id,
                statement=goal.statement,
                status=goal.status,
                created_at=goal.created_at,
            )
        )
        self.session.flush()
        return goal

    def get(self, goal_id: str) -> Optional[Goal]:
        row = self.session.get(GoalRow, goal_id)
        return _goal(row) if row else None

    def set_status(self, goal_id: str, status: str) -> None:
        row = self.session.get(GoalRow, goal_id)
        if row is None:
            raise LookupError(f"goal {goal_id} not found")
        row.status = status
        self.session.flush()

    def list_for_learner(self, learner_id: str) -> list[Goal]:
        rows = self.session.scalars(
            select(GoalRow).where(GoalRow.learner_id == learner_id).order_by(GoalRow.created_at)
        ).all()
        return [_goal(row) for row in rows]


class RoadmapRepository(Repository):
    def add(self, roadmap: Roadmap) -> Roadmap:
        self.session.add(
            RoadmapRow(
                id=roadmap.id,
                goal_id=roadmap.goal_id,
                version=roadmap.version,
                status=roadmap.status,
                created_at=_created_at_of(roadmap),
            )
        )
        # Flush parent rows before children: SQLite checks foreign keys per
        # statement, so the milestone rows must exist before the links that
        # point at them.
        self.session.flush()

        for milestone in roadmap.milestones:
            self.session.add(
                MilestoneRow(
                    id=milestone.id,
                    roadmap_id=roadmap.id,
                    title=milestone.title,
                    description=milestone.description,
                    phase=milestone.phase,
                    position=milestone.position,
                )
            )
        self.session.flush()

        for milestone in roadmap.milestones:
            for position, concept_id in enumerate(milestone.concept_ids, start=1):
                self.session.add(
                    MilestoneConceptRow(
                        milestone_id=milestone.id,
                        concept_id=concept_id,
                        position=position,
                    )
                )
        self.session.flush()
        return roadmap

    def get(self, roadmap_id: str) -> Optional[Roadmap]:
        row = self.session.get(RoadmapRow, roadmap_id)
        if row is None:
            return None
        milestones = self.session.scalars(
            select(MilestoneRow)
            .where(MilestoneRow.roadmap_id == roadmap_id)
            .order_by(MilestoneRow.position)
        ).all()
        hydrated: list[Milestone] = []
        for milestone in milestones:
            links = self.session.scalars(
                select(MilestoneConceptRow)
                .where(MilestoneConceptRow.milestone_id == milestone.id)
                .order_by(MilestoneConceptRow.position)
            ).all()
            hydrated.append(
                Milestone(
                    id=milestone.id,
                    roadmap_id=milestone.roadmap_id,
                    title=milestone.title,
                    description=milestone.description,
                    phase=milestone.phase,
                    position=milestone.position,
                    concept_ids=[link.concept_id for link in links],
                )
            )
        return Roadmap(
            id=row.id,
            goal_id=row.goal_id,
            version=row.version,
            status=row.status,
            milestones=hydrated,
        )

    def next_version(self, goal_id: str) -> int:
        highest = self.session.scalar(
            select(func.max(RoadmapRow.version)).where(RoadmapRow.goal_id == goal_id)
        )
        return int(highest or 0) + 1

    def set_status(self, roadmap_id: str, status: str) -> None:
        row = self.session.get(RoadmapRow, roadmap_id)
        if row is None:
            raise LookupError(f"roadmap {roadmap_id} not found")
        row.status = status
        self.session.flush()

    def latest_for_goal(self, goal_id: str) -> Optional[Roadmap]:
        roadmap_id = self.session.scalar(
            select(RoadmapRow.id)
            .where(RoadmapRow.goal_id == goal_id)
            .order_by(RoadmapRow.version.desc())
            .limit(1)
        )
        return self.get(roadmap_id) if roadmap_id else None


class PracticeItemRepository(Repository):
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
            )
            .order_by(PracticeItemRow.created_at, PracticeItemRow.id)
        ).all()
        return [_practice_item(row) for row in rows]

    def get(self, item_id: str) -> Optional[PracticeItem]:
        row = self.session.get(PracticeItemRow, item_id)
        return _practice_item(row) if row else None

    def items_for_concept(self, concept_id: str) -> list[PracticeItem]:
        rows = self.session.scalars(
            select(PracticeItemRow)
            .where(PracticeItemRow.concept_id == concept_id)
            .order_by(PracticeItemRow.difficulty, PracticeItemRow.id)
        ).all()
        return [_practice_item(row) for row in rows]

    def grouped_for_concepts(
        self, concept_ids: Sequence[str]
    ) -> dict[str, list[PracticeItem]]:
        ids = list(dict.fromkeys(concept_ids))
        if not ids:
            return {}
        rows = self.session.scalars(
            select(PracticeItemRow)
            .where(PracticeItemRow.concept_id.in_(ids))
            .order_by(PracticeItemRow.concept_id, PracticeItemRow.difficulty, PracticeItemRow.id)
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
            .join(TeachingApproachRow, TeachingApproachRow.id == ExplanationRow.approach_id)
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
                select(func.count()).select_from(AttemptRow).where(
                    AttemptRow.learner_id == learner_id
                )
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
            row = MasteryStateRow(learner_id=state.learner_id, concept_id=state.concept_id)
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
            self.session.scalar(select(func.count()).select_from(TeachingApproachRow)) or 0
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


@dataclass
class Repositories:
    """A unit of work: every repository bound to one session."""

    session: Session

    def __post_init__(self) -> None:
        self.learners = LearnerRepository(self.session)
        self.concepts = ConceptRepository(self.session)
        self.goals = GoalRepository(self.session)
        self.roadmaps = RoadmapRepository(self.session)
        self.items = PracticeItemRepository(self.session)
        self.attempts = AttemptRepository(self.session)
        self.approaches = TeachingApproachRepository(self.session)
        self.explanations = ExplanationRepository(self.session)
        self.mastery = MasteryRepository(self.session)
        self.reviews = ReviewRepository(self.session)
        self.study_sessions = StudySessionRepository(self.session)

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()


# -- row -> entity ---------------------------------------------------------

def _learner(row: LearnerRow) -> Learner:
    return Learner(id=row.id, handle=row.handle, created_at=row.created_at)


def _concept(row: ConceptRow) -> Concept:
    return Concept(id=row.id, slug=row.slug, name=row.name, description=row.description)


def _goal(row: GoalRow) -> Goal:
    return Goal(
        id=row.id,
        learner_id=row.learner_id,
        statement=row.statement,
        status=row.status,
        created_at=row.created_at,
    )


def _practice_item(row: PracticeItemRow) -> PracticeItem:
    return PracticeItem(
        id=row.id,
        concept_id=row.concept_id,
        prompt=row.prompt,
        answer=row.answer,
        difficulty=row.difficulty,
        explanation_id=row.explanation_id,
    )


def _teaching_approach(row: TeachingApproachRow) -> TeachingApproach:
    return TeachingApproach(
        id=row.id, code=row.code, name=row.name, description=row.description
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


def _created_at_of(entity: object):
    """Practice items and roadmaps carry no created_at attribute; stamp at write."""
    from sia.models.value_objects import utcnow

    return getattr(entity, "created_at", None) or utcnow()
