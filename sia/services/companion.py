"""The app layer the browser talks to.

v1 exposed a session-shaped API: ``/session/init``, ``/chat/stream``,
``/roadmap/{id}``, ``/day/complete``, ``/news/{id}``, ``/demo/{id}``. It kept the
conversation in a module-level dict and had no notion of what the learner could
actually do.

This module serves the same shapes from the v2 loop. A browser session is a row
in ``study_sessions``; a "day" is the milestone the learner is working through;
an answer is an attempt that moves mastery and reschedules the card. Nothing
here runs SQL: it composes the services and repositories the rest of the app
already uses, so the browser layer cannot drift from the loop underneath it.

A teaching turn is two-phase, because the lesson is written as it is sent:

    begin_turn -> tokens stream to the browser
               -> finish(body) stores the explanation, writes the check
                  question for it, and returns the tail and the metadata

Nothing is written until ``finish`` runs, so a client that disconnects mid
sentence leaves no half-taught concept behind.
"""

from __future__ import annotations

from typing import Optional

from sia.models.entities import (
    Concept,
    Roadmap,
    StudySession,
)
from sia.models.repositories import Repositories
from sia.models.value_objects import (
    OUTCOME_SCORE,
    GradedBy,
    Outcome,
    TurnRole,
    utcnow,
)
from sia.services.application import LearningService, RoadmapService
from sia.services.orchestrator import TurnRouter
from sia.services.ports import DemoPort, NewsPort
from sia.services.teaching import approach_name
from sia.services.tutoring import TutoringService

from .conversation import Conversation, record_turn
from .study_payloads import (
    _practice_line,
    decision_payload,
)
from .study_progress import StudyProgress
from .study_types import (
    AnswerResult,
    ChatReply,
    ChatTurn,
    MilestoneProgress,
    SessionSnapshot,
)


class CompanionService:
    def __init__(
        self,
        *,
        learning: LearningService,
        roadmaps: RoadmapService,
        tutoring: TutoringService,
        demo: DemoPort,
        news: NewsPort,
        mastery_threshold: float = 0.80,
        router: Optional[TurnRouter] = None,
    ) -> None:
        self.learning = learning
        self.tutoring = tutoring
        self.news = news
        self.progress = StudyProgress(learning, tutoring, mastery_threshold)
        self.conversation = Conversation(
            self.progress, roadmaps, demo, router or TurnRouter()
        )

    def start_or_resume(
        self, repos: Repositories, *, session_id: Optional[str], user_name: str
    ) -> StudySession:
        return self.progress.start_or_resume(
            repos, session_id=session_id, user_name=user_name
        )

    def milestone_progress(
        self, repos: Repositories, *, roadmap: Roadmap, learner_id: str
    ) -> list[MilestoneProgress]:
        return self.progress.milestone_progress(
            repos, roadmap=roadmap, learner_id=learner_id
        )

    def snapshot(self, repos: Repositories, *, session_id: str) -> SessionSnapshot:
        return self.progress.snapshot(repos, session_id=session_id)

    def roadmap_payload(self, repos: Repositories, *, session_id: str) -> dict:
        return self.progress.roadmap_payload(repos, session_id=session_id)

    def respond_stream(
        self, repos: Repositories, *, session_id: str, message: str
    ) -> ChatTurn:
        return self.conversation.respond_stream(
            repos, session_id=session_id, message=message
        )

    def respond(
        self, repos: Repositories, *, session_id: str, message: str
    ) -> ChatReply:
        return self.conversation.respond(repos, session_id=session_id, message=message)

    def advance(self, repos: Repositories, *, session_id: str) -> dict:
        return self.progress.advance(repos, session_id=session_id)

    def complete_day(self, repos: Repositories, *, session_id: str) -> dict:
        return self.progress.complete_day(repos, session_id=session_id)

    def demo_for(
        self,
        repos: Repositories,
        *,
        session_id: str,
        concept_slug: Optional[str] = None,
    ) -> Optional[dict]:
        return self.conversation.demo_for(
            repos, session_id=session_id, concept_slug=concept_slug
        )

    # -- writing -----------------------------------------------------------

    def record_answer(
        self,
        repos: Repositories,
        *,
        session_id: str,
        practice_item_id: str,
        outcome: Optional[str] = None,
        response: str = "",
        latency_ms: int = 0,
    ) -> AnswerResult:
        """Record an answer. Graded by default; an explicit outcome is an override."""
        session = self.progress._session(repos, session_id)
        roadmap = self.progress._active_roadmap(repos, session.learner_id)
        if roadmap is None:
            raise LookupError("this session has no confirmed roadmap")
        item = repos.items.get(practice_item_id, session.learner_id)
        if item is None:
            raise LookupError(f"practice item {practice_item_id} not found")
        concept = repos.concepts.get(item.concept_id)
        if concept is None:
            raise LookupError(
                f"practice item {practice_item_id} points at a missing concept"
            )

        if outcome:
            parsed = Outcome.parse(outcome)
            grade = OUTCOME_SCORE[parsed]
            graded_by = GradedBy.SELF.value
            feedback = ""
        else:
            judged = self.tutoring.grade(concept=concept, item=item, answer=response)
            parsed, grade = judged.outcome, judged.score
            graded_by, feedback = judged.graded_by, judged.feedback

        result = self.learning.record_attempt(
            repos,
            learner_id=session.learner_id,
            item=item,
            outcome=parsed,
            response_text=response,
            latency_ms=latency_ms,
            at=utcnow(),
            roadmap=roadmap,
            grade=grade,
            graded_by=graded_by,
            feedback=feedback,
        )

        following = result.next
        next_payload = None
        if following is not None:
            following = following.with_item(
                self.tutoring.ensure_item(
                    repos,
                    learner_id=session.learner_id,
                    concept=following.concept,
                    mastery=repos.mastery.get(session.learner_id, following.concept.id),
                )
            )
            next_payload = decision_payload(
                following, self.progress._explanation_of(repos, following)
            )

        explanation = (
            repos.explanations.get(item.explanation_id) if item.explanation_id else None
        )
        judged_text = (
            f"Graded {grade:.2f} ({result.attempt.outcome})"
            if graded_by != GradedBy.SELF.value
            else f"Recorded as {result.attempt.outcome}"
        )
        lines = [f"{judged_text} on {concept.name}."]
        if feedback:
            lines.append(feedback)
        lines.append(
            f"Mastery is now {result.mastery.score:.2f} ({result.mastery.band.value}), "
            f"next review in {result.card.interval_days:g} day(s)."
        )
        if next_payload is not None:
            lines.extend(["", _practice_line(next_payload)])
        message = "\n".join(lines)

        record_turn(
            repos,
            session_id,
            TurnRole.LEARNER,
            f"answer: {response or result.attempt.outcome}",
        )
        record_turn(repos, session_id, TurnRole.TUTOR, message)
        return AnswerResult(
            attempt_id=result.attempt.id,
            concept_name=concept.name,
            outcome=result.attempt.outcome,
            mastery=result.mastery.score,
            band=result.mastery.band.value,
            interval_days=result.card.interval_days,
            due_at=result.card.due_at,
            message=message,
            next_item=next_payload,
            grade=grade,
            graded_by=graded_by,
            feedback=feedback,
            approach=explanation.approach_code if explanation else "",
            approach_name=(
                approach_name(explanation.approach_code) if explanation else ""
            ),
        )

    def news_for(self, repos: Repositories, *, session_id: str) -> dict:
        session = self.progress._session(repos, session_id)
        roadmap = self.progress._active_roadmap(repos, session.learner_id)
        concepts: list[Concept] = []
        if roadmap is not None:
            rows = self.progress.milestone_progress(
                repos, roadmap=roadmap, learner_id=session.learner_id
            )
            active = next((row for row in rows if row.is_active), None)
            concepts = [view.concept for view in (active.concepts if active else [])]
            if not concepts:
                concepts = list(
                    repos.concepts.by_ids(roadmap.concepts_in_order()).values()
                )
        digest = self.news.digest(concepts=concepts)
        return {
            "headline": digest.headline,
            "articles": [
                {
                    "tag": article.tag,
                    "title": article.title,
                    "summary": article.summary,
                    "source": article.source,
                    "url": article.url,
                }
                for article in digest.articles
            ],
            "source": digest.source,
            "message": digest.message,
        }
