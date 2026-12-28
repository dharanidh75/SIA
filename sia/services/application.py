"""Application services: the use cases the controllers call.

This is where the loop closes. ``LearningService.record_attempt`` writes the
attempt, folds it into mastery, reschedules the card and returns the next
decision — one transaction, one place to read the whole rule.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from sia.models.entities import (
    Attempt,
    Concept,
    Goal,
    MasteryState,
    Milestone,
    PracticeItem,
    ReviewCard,
    Roadmap,
)
from sia.models.repositories import Repositories
from sia.models.value_objects import (
    OUTCOME_SCORE,
    GoalStatus,
    Outcome,
    Phase,
    RoadmapStatus,
    new_id,
)
from sia.services.mastery import MasteryModel
from sia.services.planner import AdaptivePlanner, PracticeDecision
from sia.services.ports import RoadmapPlannerPort
from sia.services.scheduling import ReviewScheduler

VALID_PHASES = {phase.value for phase in Phase}


@dataclass
class AttemptResult:
    attempt: Attempt
    concept: Concept
    mastery: MasteryState
    card: ReviewCard
    next: Optional[PracticeDecision]


class LearningService:
    def __init__(
        self,
        *,
        mastery_model: MasteryModel,
        scheduler: ReviewScheduler,
        planner: AdaptivePlanner,
        mastery_threshold: float = 0.80,
        prerequisite_threshold: float = 0.60,
    ) -> None:
        self.mastery_model = mastery_model
        self.scheduler = scheduler
        self.planner = planner
        self.mastery_threshold = mastery_threshold
        self.prerequisite_threshold = prerequisite_threshold

    # -- reading the loop --------------------------------------------------

    def next_decision(
        self, repos: Repositories, *, learner_id: str, roadmap: Roadmap, now: datetime
    ) -> Optional[PracticeDecision]:
        concept_ids = roadmap.concepts_in_order()
        return self.planner.choose(
            concepts=repos.concepts.by_ids(concept_ids),
            roadmap_concept_ids=concept_ids,
            mastery=repos.mastery.get_map(learner_id),
            cards=repos.reviews.get_map(learner_id),
            items_by_concept=repos.items.grouped_for_concepts(concept_ids, learner_id),
            prerequisites=repos.concepts.prerequisites(),
            attempt_counts=repos.items.attempt_counts(learner_id),
            now=now,
        )

    def due_concept_ids(
        self, repos: Repositories, *, learner_id: str, now: datetime
    ) -> list[str]:
        return sorted(
            concept_id
            for concept_id, card in repos.reviews.get_map(learner_id).items()
            if card.is_due(now)
        )

    # -- writing the loop --------------------------------------------------

    def record_attempt(
        self,
        repos: Repositories,
        *,
        learner_id: str,
        item: PracticeItem,
        outcome: Outcome,
        response_text: str = "",
        latency_ms: int = 0,
        at: datetime,
        roadmap: Optional[Roadmap] = None,
        grade: Optional[float] = None,
        graded_by: str = "self",
        feedback: str = "",
    ) -> AttemptResult:
        """Write the answer, move mastery, reschedule the card, choose what is next.

        ``outcome`` is what the mastery model consumes. When the answer was
        graded, ``grade`` is the number the grade came from and ``graded_by``
        says who produced it; when the learner judged it themselves, the outcome
        is theirs and the grade is that outcome's value.
        """
        concept = repos.concepts.get(item.concept_id)
        if concept is None:
            raise LookupError(f"practice item {item.id} points at a missing concept")

        attempt = Attempt(
            id=new_id(),
            learner_id=learner_id,
            practice_item_id=item.id,
            outcome=outcome.value,
            response_text=response_text,
            latency_ms=latency_ms,
            attempted_at=at,
            grade=OUTCOME_SCORE[outcome] if grade is None else grade,
            graded_by=graded_by,
            feedback=feedback,
        )
        repos.attempts.add(attempt)

        state = repos.mastery.get(learner_id, concept.id) or MasteryState(
            learner_id=learner_id, concept_id=concept.id
        )
        state.apply(
            outcome=outcome, difficulty=item.difficulty, at=at, model=self.mastery_model
        )
        repos.mastery.save(state)

        card = repos.reviews.get_map(learner_id).get(concept.id) or ReviewCard(
            learner_id=learner_id,
            concept_id=concept.id,
            due_at=at,
            interval_days=self.scheduler.base_days,
        )
        card.reschedule(
            outcome=outcome, at=at, mastery=state.score, scheduler=self.scheduler
        )
        repos.reviews.save(card)

        following = (
            self.next_decision(repos, learner_id=learner_id, roadmap=roadmap, now=at)
            if roadmap is not None
            else None
        )
        return AttemptResult(
            attempt=attempt, concept=concept, mastery=state, card=card, next=following
        )


class RoadmapService:
    """Turns a goal statement into a versioned roadmap."""

    def __init__(self, planner: RoadmapPlannerPort) -> None:
        self.planner = planner

    def draft(self, repos: Repositories, *, goal: Goal) -> Roadmap:
        catalog = repos.concepts.all()
        if not catalog:
            raise LookupError("the concept catalog is empty; seed the database first")

        drafts = self.planner.draft(statement=goal.statement, catalog=catalog)
        by_slug = {concept.slug: concept.id for concept in catalog}

        roadmap = Roadmap(
            id=new_id(),
            goal_id=goal.id,
            version=repos.roadmaps.next_version(goal.id),
            status=RoadmapStatus.DRAFT.value,
        )
        for position, draft in enumerate(drafts, start=1):
            concept_ids = [
                by_slug[slug] for slug in draft.concept_slugs if slug in by_slug
            ]
            if not concept_ids:
                continue
            roadmap.milestones.append(
                Milestone(
                    id=new_id(),
                    roadmap_id=roadmap.id,
                    title=draft.title,
                    description=draft.description,
                    phase=draft.phase
                    if draft.phase in VALID_PHASES
                    else Phase.FOUNDATIONAL.value,
                    position=position,
                    concept_ids=concept_ids,
                )
            )

        if not roadmap.milestones:
            raise LookupError("the planner produced no milestones for this goal")

        repos.roadmaps.add(roadmap)
        return roadmap

    def confirm(self, repos: Repositories, *, roadmap: Roadmap) -> Roadmap:
        """Promote a draft roadmap to active and activate its goal.

        Only one roadmap per learner is active: confirming a newer version
        retires the older goal, so a learner is never working through two plans
        at once. Both the HTTP endpoint and the chat flow go through here.
        """
        goal = repos.goals.get(roadmap.goal_id)
        if goal is None:
            raise LookupError(f"roadmap {roadmap.id} has no goal")

        for other in repos.goals.list_for_learner(goal.learner_id):
            if other.id != goal.id and other.status == GoalStatus.ACTIVE.value:
                repos.goals.set_status(other.id, GoalStatus.DRAFT.value)

        repos.roadmaps.set_status(roadmap.id, RoadmapStatus.ACTIVE.value)
        repos.goals.set_status(goal.id, GoalStatus.ACTIVE.value)
        return repos.roadmaps.get(roadmap.id) or roadmap
