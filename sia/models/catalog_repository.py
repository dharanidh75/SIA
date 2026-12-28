from __future__ import annotations

from typing import Iterable, Optional

from sqlalchemy import func, select

from sia.models.entities import (
    Concept,
    Goal,
    Learner,
    Milestone,
    Roadmap,
)
from sia.models.orm import (
    ConceptPrerequisiteRow,
    ConceptRow,
    GoalRow,
    LearnerRow,
    MilestoneConceptRow,
    MilestoneRow,
    RoadmapRow,
)

from .repository_base import Repository, _created_at_of


class LearnerRepository(Repository):
    def add(self, learner: Learner) -> Learner:
        self.session.add(
            LearnerRow(
                id=learner.id, handle=learner.handle, created_at=learner.created_at
            )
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
        return int(
            self.session.scalar(select(func.count()).select_from(LearnerRow)) or 0
        )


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
        rows = self.session.scalars(
            select(ConceptRow).where(ConceptRow.id.in_(ids))
        ).all()
        return {row.id: _concept(row) for row in rows}

    def add_prerequisite(self, concept_id: str, prerequisite_id: str) -> None:
        self.session.add(
            ConceptPrerequisiteRow(
                concept_id=concept_id, prerequisite_id=prerequisite_id
            )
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
            select(GoalRow)
            .where(GoalRow.learner_id == learner_id)
            .order_by(GoalRow.created_at)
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
