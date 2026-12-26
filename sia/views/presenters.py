"""Response contracts and the functions that build them.

A presenter is the only place that decides what a client sees. Entities are
never returned directly: that keeps the API stable when the domain changes, and
stops a new column leaking into the response by accident.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel

from sia.models.entities import Concept, Learner, MasteryState, Milestone, Roadmap
from sia.models.value_objects import band_for
from sia.services.planner import PracticeDecision
from sia.services.ports import Lesson


class LearnerOut(BaseModel):
    id: str
    handle: str
    created_at: datetime
    goals: int = 0
    attempts: int = 0


class ConceptOut(BaseModel):
    id: str
    slug: str
    name: str
    description: str
    mastery: float
    band: str
    evidence_count: int


class MilestoneOut(BaseModel):
    id: str
    title: str
    description: str
    phase: str
    position: int
    concepts: list[ConceptOut]


class RoadmapOut(BaseModel):
    id: str
    goal_id: str
    version: int
    status: str
    milestones: list[MilestoneOut]
    concept_count: int


class GoalOut(BaseModel):
    id: str
    learner_id: str
    statement: str
    status: str
    created_at: datetime
    roadmap: Optional[RoadmapOut] = None


class ItemOut(BaseModel):
    id: str
    prompt: str
    difficulty: int


class ConceptRef(BaseModel):
    id: str
    slug: str
    name: str


class DecisionOut(BaseModel):
    concept: ConceptRef
    item: Optional[ItemOut]
    reason: str
    mastery: float
    evidence_count: int
    due_at: Optional[datetime]
    explanation: str
    approach: str = ""
    approach_name: str = ""
    depth: int = 0


class AttemptOut(BaseModel):
    id: str
    practice_item_id: str
    concept: ConceptRef
    outcome: str
    attempted_at: datetime
    mastery: float
    band: str
    interval_days: float
    due_at: datetime
    next: Optional[DecisionOut]
    grade: Optional[float] = None
    graded_by: str = "self"
    feedback: str = ""
    approach: str = ""
    approach_name: str = ""


class ProgressOut(BaseModel):
    learner_id: str
    concepts: list[ConceptOut]
    due_count: int
    mastered_count: int
    weakest: list[ConceptRef]
    next: Optional[DecisionOut]


class LessonOut(BaseModel):
    concept_slug: str
    title: str
    body: str
    source: str
    approach: str = ""
    approach_name: str = ""
    depth: int = 0


class SessionOut(BaseModel):
    id: str
    learner_id: str
    started_at: datetime


class TurnOut(BaseModel):
    id: str
    session_id: str
    role: str
    content: str
    created_at: datetime


class HealthOut(BaseModel):
    status: str
    version: str
    tutor: str
    grader: str
    roadmap_planner: str
    database: str
    concepts: int
    practice_items: int
    approaches: int
    explanations: int


class ApproachOut(BaseModel):
    code: str
    name: str
    attempts: int
    mean_score: float
    smoothed: float


class TeachingChoiceOut(BaseModel):
    approach: str
    approach_name: str
    depth: int
    rationale: str


class TeachingPolicyOut(BaseModel):
    scope: str
    chosen: TeachingChoiceOut
    approaches: list[ApproachOut]


# -- builders --------------------------------------------------------------

_REASON_TEXT = {
    "due_review": "a review that is due, lowest mastery first",
    "frontier": "the weakest concept whose prerequisites are met",
    "maintenance": "the weakest concept overall, because nothing is due",
    "lesson": "the concept you are on",
}


def learner_view(
    learner: Learner, *, goals: int = 0, attempts: int = 0
) -> LearnerOut:
    return LearnerOut(
        id=learner.id,
        handle=learner.handle,
        created_at=learner.created_at,
        goals=goals,
        attempts=attempts,
    )


def concept_view(concept: Concept, state: Optional[MasteryState]) -> ConceptOut:
    score = state.score if state else 0.0
    evidence = state.evidence_count if state else 0
    return ConceptOut(
        id=concept.id,
        slug=concept.slug,
        name=concept.name,
        description=concept.description,
        mastery=score,
        band=band_for(score, evidence).value,
        evidence_count=evidence,
    )


def roadmap_view(
    roadmap: Roadmap, concepts: dict[str, Concept], mastery: dict[str, MasteryState]
) -> RoadmapOut:
    milestones: list[MilestoneOut] = []
    for milestone in sorted(roadmap.milestones, key=lambda m: m.position):
        milestones.append(_milestone_view(milestone, concepts, mastery))
    return RoadmapOut(
        id=roadmap.id,
        goal_id=roadmap.goal_id,
        version=roadmap.version,
        status=roadmap.status,
        milestones=milestones,
        concept_count=len(roadmap.concepts_in_order()),
    )


def _milestone_view(
    milestone: Milestone, concepts: dict[str, Concept], mastery: dict[str, MasteryState]
) -> MilestoneOut:
    return MilestoneOut(
        id=milestone.id,
        title=milestone.title,
        description=milestone.description,
        phase=milestone.phase,
        position=milestone.position,
        concepts=[
            concept_view(concepts[cid], mastery.get(cid))
            for cid in milestone.concept_ids
            if cid in concepts
        ],
    )


def decision_view(
    decision: Optional[PracticeDecision], *, approach: str = "", depth: int = 0
) -> Optional[DecisionOut]:
    if decision is None:
        return None
    from sia.services.teaching import approach_name

    return DecisionOut(
        concept=ConceptRef(
            id=decision.concept.id, slug=decision.concept.slug, name=decision.concept.name
        ),
        item=(
            ItemOut(
                id=decision.item.id,
                prompt=decision.item.prompt,
                difficulty=decision.item.difficulty,
            )
            if decision.item is not None
            else None
        ),
        reason=decision.reason,
        mastery=decision.mastery,
        evidence_count=decision.evidence_count,
        due_at=decision.due_at,
        approach=approach,
        approach_name=approach_name(approach) if approach else "",
        depth=depth,
        explanation=(
            f"{decision.concept.name} was chosen because it is "
            f"{_REASON_TEXT.get(decision.reason, decision.reason)} "
            f"(mastery {decision.mastery:.2f}, "
            f"{decision.evidence_count} "
            f"{'attempt' if decision.evidence_count == 1 else 'attempts'} so far)."
        ),
    )


def progress_view(
    *,
    learner_id: str,
    concepts: dict[str, Concept],
    mastery: dict[str, MasteryState],
    due_concept_ids: list[str],
    now: datetime,
) -> ProgressOut:
    ordered = sorted(concepts.values(), key=lambda c: c.slug)
    views = [concept_view(concept, mastery.get(concept.id)) for concept in ordered]
    weakest = sorted(
        ordered, key=lambda c: (mastery.get(c.id).score if mastery.get(c.id) else 0.0, c.slug)
    )[:3]
    return ProgressOut(
        learner_id=learner_id,
        concepts=views,
        due_count=len(due_concept_ids),
        mastered_count=sum(1 for view in views if view.band == "mastered"),
        weakest=[ConceptRef(id=c.id, slug=c.slug, name=c.name) for c in weakest],
        next=None,
    )


def lesson_view(lesson: Lesson) -> LessonOut:
    from sia.services.teaching import approach_name

    return LessonOut(
        concept_slug=lesson.concept_slug,
        title=lesson.title,
        body=lesson.body,
        source=lesson.source,
        approach=lesson.approach,
        approach_name=approach_name(lesson.approach) if lesson.approach else "",
        depth=lesson.depth,
    )


def teaching_view(payload: dict) -> TeachingPolicyOut:
    return TeachingPolicyOut(
        scope=payload.get("scope", "none"),
        chosen=TeachingChoiceOut(**payload["chosen"]),
        approaches=[ApproachOut(**row) for row in payload.get("approaches", [])],
    )


def health_view(
    *,
    version: str,
    tutor: str,
    grader: str,
    roadmap_planner: str,
    database: str,
    concepts: int,
    practice_items: int,
    approaches: int,
    explanations: int,
) -> HealthOut:
    return HealthOut(
        status="ok",
        version=version,
        tutor=tutor,
        grader=grader,
        roadmap_planner=roadmap_planner,
        database=database,
        concepts=concepts,
        practice_items=practice_items,
        approaches=approaches,
        explanations=explanations,
    )
