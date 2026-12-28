"""Teaching: choose how, write the lesson, write the check question, grade it.

This is the use-case layer for the second thing SIA learns. It sits between the
policy (pure, testable) and the ports (a model, or the scripted adapter) and
owns the order of operations:

    policy picks an approach for this learner on this concept
      -> tutor streams the explanation in that shape
        -> tutor writes the check question that tests it that way
          -> the question is stored against the explanation that produced it
            -> the learner's answer is graded, and the grade scores that choice

Nothing here runs SQL and nothing here knows which model, if any, is answering.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from sia.models.entities import Concept, Explanation, MasteryState, PracticeItem
from sia.models.repositories import Repositories
from sia.models.value_objects import MasteryBand, new_id, utcnow
from sia.services.ports import ExplanationStream, Grade, GraderPort, TutorPort
from sia.services.teaching import (
    ApproachStat,
    TeachingChoice,
    TeachingPolicy,
    phase_of,
    scoped_totals,
)


@dataclass
class TeachingSession:
    """A lesson in progress: the choice behind it, and the tokens as they come."""

    concept: Concept
    approach: str
    approach_name: str
    depth: int
    rationale: str
    scope: str
    stats: tuple[ApproachStat, ...]
    stream: ExplanationStream


@dataclass
class TeachingResult:
    question_source: str
    explanation: Explanation
    item: PracticeItem
    choice: TeachingChoice
    scope: str


class TutoringService:
    def __init__(
        self,
        *,
        tutor: TutorPort,
        grader: GraderPort,
        policy: Optional[TeachingPolicy] = None,
    ) -> None:
        self.tutor = tutor
        self.grader = grader
        self.policy = policy or TeachingPolicy()

    # -- the choice --------------------------------------------------------

    def choose(
        self,
        repos: Repositories,
        *,
        learner_id: str,
        concept: Concept,
        mastery: Optional[MasteryState] = None,
    ) -> tuple[TeachingChoice, str]:
        """What shape to teach this concept in, and how narrow the evidence was."""
        phase = phase_of(concept)
        same_phase = [c.id for c in repos.concepts.all() if phase_of(c) == phase]
        totals, scope = scoped_totals(
            phase_totals=repos.attempts.approach_totals(
                learner_id, concept_ids=same_phase
            ),
            all_totals=repos.attempts.approach_totals(learner_id),
        )
        band = mastery.band if mastery else MasteryBand.UNSEEN
        return self.policy.choose(totals=totals, band=band), scope

    # -- teaching ----------------------------------------------------------

    def begin(
        self,
        repos: Repositories,
        *,
        learner_id: str,
        concept: Concept,
        mastery: Optional[MasteryState] = None,
    ) -> TeachingSession:
        choice, scope = self.choose(
            repos, learner_id=learner_id, concept=concept, mastery=mastery
        )
        stream = self.tutor.stream_explain(
            concept=concept,
            mastery=mastery,
            approach=choice.approach,
            depth=choice.depth,
            learner_brief=self._brief(repos, learner_id),
        )
        return TeachingSession(
            concept=concept,
            approach=choice.approach,
            approach_name=choice.approach_name,
            depth=choice.depth,
            rationale=choice.rationale,
            scope=scope,
            stats=choice.stats,
            stream=stream,
        )

    def record_explanation(
        self,
        repos: Repositories,
        *,
        learner_id: str,
        session: TeachingSession,
        body: str,
        at: Optional[datetime] = None,
    ) -> Explanation:
        """Store how this concept was just taught, and how deep it went."""
        return repos.explanations.add(
            Explanation(
                id=new_id(),
                learner_id=learner_id,
                concept_id=session.concept.id,
                approach_code=session.approach,
                depth=session.depth,
                rationale=session.rationale,
                body=body,
                created_at=at or utcnow(),
            )
        )

    def complete(
        self,
        repos: Repositories,
        *,
        learner_id: str,
        session: TeachingSession,
        body: str,
        session_id: Optional[str] = None,
        at: Optional[datetime] = None,
    ) -> TeachingResult:
        """Store the explanation and the question written for it, in one step."""
        explanation = self.record_explanation(
            repos, learner_id=learner_id, session=session, body=body, at=at
        )
        mastery = repos.mastery.get(learner_id, session.concept.id)
        question = self.tutor.check_question(
            concept=session.concept,
            mastery=mastery,
            approach=session.approach,
            depth=session.depth,
            explanation=body,
        )
        item = repos.items.add(
            PracticeItem(
                id=new_id(),
                concept_id=session.concept.id,
                prompt=question.prompt,
                answer=question.expected,
                difficulty=question.difficulty,
                explanation_id=explanation.id,
            )
        )
        return TeachingResult(
            question_source=question.source,
            explanation=explanation,
            item=item,
            choice=TeachingChoice(
                approach=session.approach,
                approach_name=session.approach_name,
                depth=session.depth,
                rationale=session.rationale,
                stats=session.stats,
            ),
            scope=session.scope,
        )

    def ensure_item(
        self,
        repos: Repositories,
        *,
        learner_id: str,
        concept: Concept,
        mastery: Optional[MasteryState] = None,
    ) -> PracticeItem:
        """The question for this concept: the unanswered one, or a fresh one.

        Served without a lesson (the API asked for the next item directly, or the
        learner answered and the loop moved on), the choice is still recorded:
        the question was written for that approach, so the answer to it says
        something about the approach.
        """
        pending = repos.items.unanswered_for_concept(learner_id, concept.id)
        if pending:
            return pending[0]

        choice, scope = self.choose(
            repos, learner_id=learner_id, concept=concept, mastery=mastery
        )
        explanation = repos.explanations.add(
            Explanation(
                id=new_id(),
                learner_id=learner_id,
                concept_id=concept.id,
                approach_code=choice.approach,
                depth=choice.depth,
                rationale=choice.rationale + " Served as a question, with no lesson.",
                body="",
                created_at=utcnow(),
            )
        )
        question = self.tutor.check_question(
            concept=concept,
            mastery=mastery,
            approach=choice.approach,
            depth=choice.depth,
        )
        return repos.items.add(
            PracticeItem(
                id=new_id(),
                concept_id=concept.id,
                prompt=question.prompt,
                answer=question.expected,
                difficulty=question.difficulty,
                explanation_id=explanation.id,
            )
        )

    # -- grading -----------------------------------------------------------

    def grade(self, *, concept: Concept, item: PracticeItem, answer: str) -> Grade:
        return self.grader.grade(
            concept=concept,
            question=item.prompt,
            expected=item.answer,
            answer=answer,
        )

    # -- reading -----------------------------------------------------------

    def policy_view(
        self,
        repos: Repositories,
        *,
        learner_id: str,
        concept: Optional[Concept] = None,
    ) -> dict:
        """The policy's current state, for the API and the sidebar."""
        if concept is None:
            totals = repos.attempts.approach_totals(learner_id)
            scope = "all" if totals else "none"
            choice = self.policy.choose(totals=totals, band=MasteryBand.UNSEEN)
        else:
            choice, scope = self.choose(
                repos,
                learner_id=learner_id,
                concept=concept,
                mastery=repos.mastery.get(learner_id, concept.id),
            )
        return {
            "scope": scope,
            "chosen": {
                "approach": choice.approach,
                "approach_name": choice.approach_name,
                "depth": choice.depth,
                "rationale": choice.rationale,
            },
            "approaches": [
                {
                    "code": row.code,
                    "name": row.name,
                    "attempts": row.attempts,
                    "mean_score": row.mean_score,
                    "smoothed": row.smoothed,
                }
                for row in choice.stats
            ],
        }

    def _brief(self, repos: Repositories, learner_id: str) -> str:
        """What the tutor is told about this learner, in one line."""
        recent = repos.attempts.list_for_learner(learner_id, limit=5)
        if not recent:
            return ""
        outcomes = ", ".join(attempt.outcome for attempt in recent)
        return f"last {len(recent)} answers: {outcomes}"
