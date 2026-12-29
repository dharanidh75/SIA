"""Repositories: the only layer that reads or writes the database.

Each repository maps rows to entities and back. Controllers and services never
see a SQLAlchemy row, so persistence can change without touching the policy,
and the policy can be tested against fake repositories.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from .accounts import Accounts
from .catalog_repository import ConceptRepository as ConceptRepository
from .catalog_repository import GoalRepository as GoalRepository
from .catalog_repository import LearnerRepository as LearnerRepository
from .catalog_repository import RoadmapRepository as RoadmapRepository
from .practice_repository import AttemptRepository as AttemptRepository
from .practice_repository import MasteryRepository as MasteryRepository
from .practice_repository import PracticeItemRepository as PracticeItemRepository
from .practice_repository import ReviewRepository as ReviewRepository
from .repository_base import Repository as Repository
from .teaching_repository import ExplanationRepository as ExplanationRepository
from .teaching_repository import StudySessionRepository as StudySessionRepository
from .teaching_repository import (
    TeachingApproachRepository as TeachingApproachRepository,
)


@dataclass
class Repositories:
    """A unit of work: every repository bound to one session."""

    session: Session

    def __post_init__(self) -> None:
        self.accounts = Accounts(self.session)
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
        self.study_sessions = StudySessionRepository(self.session, self.accounts)

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()
