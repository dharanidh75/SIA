"""ORM mapping.

One class per table in ``sia/db/migrations``. The mapping deliberately contains
no relationships and no business logic: queries live in the repositories and
behaviour lives in the entities, so a change to one does not ripple through the
others. ``tests/test_schema.py`` asserts this mapping and the migration agree.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class SchemaMigrationRow(Base):
    __tablename__ = "schema_migrations"

    version: Mapped[str] = mapped_column(Text, primary_key=True)
    applied_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class LearnerRow(Base):
    __tablename__ = "learners"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    handle: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class GoalRow(Base):
    __tablename__ = "goals"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    learner_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("learners.id"), nullable=False
    )
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class RoadmapRow(Base):
    __tablename__ = "roadmaps"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    goal_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("goals.id"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class ConceptRow(Base):
    __tablename__ = "concepts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    slug: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")


class MilestoneRow(Base):
    __tablename__ = "milestones"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    roadmap_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("roadmaps.id"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    phase: Mapped[str] = mapped_column(String(20), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)


class MilestoneConceptRow(Base):
    __tablename__ = "milestone_concepts"

    milestone_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("milestones.id"), primary_key=True
    )
    concept_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("concepts.id"), primary_key=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)


class ConceptPrerequisiteRow(Base):
    __tablename__ = "concept_prerequisites"

    concept_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("concepts.id"), primary_key=True
    )
    prerequisite_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("concepts.id"), primary_key=True
    )


class TeachingApproachRow(Base):
    __tablename__ = "teaching_approaches"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    code: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")


class ExplanationRow(Base):
    __tablename__ = "explanations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    learner_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("learners.id"), nullable=False
    )
    concept_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("concepts.id"), nullable=False
    )
    approach_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("teaching_approaches.id"), nullable=False
    )
    depth: Mapped[int] = mapped_column(Integer, nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False, default="")
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class PracticeItemRow(Base):
    __tablename__ = "practice_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    concept_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("concepts.id"), nullable=False
    )
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    answer: Mapped[str] = mapped_column(Text, nullable=False)
    difficulty: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    explanation_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("explanations.id"), nullable=True
    )


class StudySessionRow(Base):
    __tablename__ = "study_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    learner_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("learners.id"), nullable=False
    )
    started_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class TurnRow(Base):
    __tablename__ = "turns"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("study_sessions.id"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class AttemptRow(Base):
    __tablename__ = "attempts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    learner_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("learners.id"), nullable=False
    )
    practice_item_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("practice_items.id"), nullable=False
    )
    outcome: Mapped[str] = mapped_column(String(20), nullable=False)
    response_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    attempted_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    grade: Mapped[float | None] = mapped_column(Float, nullable=True)
    graded_by: Mapped[str] = mapped_column(String(20), nullable=False, default="self")
    feedback: Mapped[str] = mapped_column(Text, nullable=False, default="")


class MasteryStateRow(Base):
    __tablename__ = "mastery_states"

    learner_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("learners.id"), primary_key=True
    )
    concept_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("concepts.id"), primary_key=True
    )
    score: Mapped[float] = mapped_column(Float, nullable=False)
    evidence_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class ReviewCardRow(Base):
    __tablename__ = "review_cards"

    learner_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("learners.id"), primary_key=True
    )
    concept_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("concepts.id"), primary_key=True
    )
    due_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    interval_days: Mapped[float] = mapped_column(Float, nullable=False)
    streak: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    lapses: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class VersionRow(Base):
    __tablename__ = "sia_version"
    version_num: Mapped[str] = mapped_column(String(32), primary_key=True)


class AccountRow(Base):
    __tablename__ = "accounts"
    subject: Mapped[str] = mapped_column(Text, primary_key=True)
    learner_id: Mapped[str] = mapped_column(ForeignKey("learners.id"), unique=True)
    linked_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.current_timestamp()
    )


class ReceiptRow(Base):
    __tablename__ = "answer_receipts"
    learner_id: Mapped[str] = mapped_column(ForeignKey("learners.id"), primary_key=True)
    request_key: Mapped[str] = mapped_column(Text, primary_key=True)
    fingerprint: Mapped[str] = mapped_column(Text)
    result: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.current_timestamp()
    )
