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

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Iterator, Optional

from sia.models.entities import Concept, Goal, MasteryState, Milestone, Roadmap, StudySession
from sia.models.repositories import Repositories
from sia.models.value_objects import (
    OUTCOME_SCORE,
    GoalStatus,
    GradedBy,
    Outcome,
    TurnRole,
    band_for,
    new_id,
    utcnow,
)
from sia.services.application import LearningService, RoadmapService
from sia.services.orchestrator import Intent, TurnRouter
from sia.services.planner import PracticeDecision
from sia.services.ports import DemoPort, NewsPort
from sia.services.teaching import approach_name
from sia.services.tutoring import TeachingSession, TutoringService

GREETINGS = {
    "hi", "hii", "hey", "hello", "yo", "hlo", "hai", "sup",
    "good morning", "good evening", "good afternoon", "test",
}

_WORD = re.compile(r"\s*\S+\s*")


@dataclass(frozen=True)
class ConceptProgress:
    concept: Concept
    score: float
    band: str
    evidence_count: int
    last_attempt_at: Optional[datetime] = None


@dataclass(frozen=True)
class MilestoneProgress:
    milestone: Milestone
    concepts: list[ConceptProgress]
    completed: bool
    is_active: bool


@dataclass
class ChatReply:
    text: str
    meta: dict


@dataclass
class ChatFinish:
    """What a turn produces once the stream has been read."""

    tail: str
    meta: dict


@dataclass
class ChatTurn:
    """A reply being written: tokens now, the rest when ``finish`` is called."""

    tokens: Iterator[str]
    finish: Callable[[str], ChatFinish]


@dataclass
class SessionSnapshot:
    session_id: str
    learner_id: str
    roadmap_status: str
    current_tech_stack: str
    current_day: int
    day_completed: bool
    active_node_title: Optional[str]
    goal_statement: str = ""
    roadmap_id: Optional[str] = None
    practice_item: Optional[dict] = None


@dataclass
class AnswerResult:
    attempt_id: str
    concept_name: str
    outcome: str
    mastery: float
    band: str
    interval_days: float
    due_at: datetime
    message: str
    next_item: Optional[dict] = None
    grade: Optional[float] = None
    graded_by: str = "self"
    feedback: str = ""
    approach: str = ""
    approach_name: str = ""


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
        self.roadmaps = roadmaps
        self.tutoring = tutoring
        self.demo = demo
        self.news = news
        self.mastery_threshold = mastery_threshold
        self.router = router or TurnRouter()

    # -- sessions ----------------------------------------------------------

    def start_or_resume(
        self, repos: Repositories, *, session_id: Optional[str], user_name: str
    ) -> StudySession:
        """Resume a browser session, or open one for the learner behind a handle."""
        if session_id:
            existing = repos.study_sessions.get(session_id)
            if existing is not None:
                return existing
        handle = (user_name or "Learner").strip()[:120] or "Learner"
        learner = repos.learners.get_by_handle(handle)
        if learner is None:
            from sia.models.entities import Learner

            learner = repos.learners.add(
                Learner(id=new_id(), handle=handle, created_at=utcnow())
            )
        return repos.study_sessions.add(
            StudySession(id=new_id(), learner_id=learner.id, started_at=utcnow())
        )

    def _session(self, repos: Repositories, session_id: str) -> StudySession:
        session = repos.study_sessions.get(session_id)
        if session is None:
            raise LookupError(f"session {session_id} not found")
        return session

    def _active_roadmap(self, repos: Repositories, learner_id: str) -> Optional[Roadmap]:
        goals = [
            goal
            for goal in repos.goals.list_for_learner(learner_id)
            if goal.status == GoalStatus.ACTIVE.value
        ]
        if not goals:
            return None
        roadmap = repos.roadmaps.latest_for_goal(goals[-1].id)
        if roadmap is None or not roadmap.is_active():
            return None
        return roadmap

    # -- reading the plan --------------------------------------------------

    def milestone_progress(
        self, repos: Repositories, *, roadmap: Roadmap, learner_id: str
    ) -> list[MilestoneProgress]:
        concepts = repos.concepts.by_ids(roadmap.concepts_in_order())
        mastery = repos.mastery.get_map(learner_id)
        rows: list[MilestoneProgress] = []
        for milestone in sorted(roadmap.milestones, key=lambda m: m.position):
            views = [
                _concept_progress(concepts[cid], mastery.get(cid))
                for cid in milestone.concept_ids
                if cid in concepts
            ]
            completed = bool(views) and all(
                view.evidence_count > 0 and view.score >= self.mastery_threshold
                for view in views
            )
            rows.append(
                MilestoneProgress(
                    milestone=milestone, concepts=views, completed=completed, is_active=False
                )
            )
        if not rows:
            return rows

        # The milestone in focus is the first unfinished one. A finished
        # milestone keeps the focus until the learner starts the next one, so
        # "milestone complete" is a state they can actually see and act on
        # rather than a moment that passes in the same response.
        index = next((i for i, row in enumerate(rows) if not row.completed), len(rows) - 1)
        if index > 0:
            previous = rows[index - 1]
            finished_at = max(
                (view.last_attempt_at for view in previous.concepts if view.last_attempt_at),
                default=None,
            )
            # Work already done in the next milestone only counts as "started"
            # if it happened after this one was finished.
            started_since = finished_at is None or any(
                view.last_attempt_at is not None and view.last_attempt_at > finished_at
                for view in rows[index].concepts
            )
            if previous.completed and not started_since:
                index -= 1

        focus = rows[index]
        rows[index] = MilestoneProgress(
            milestone=focus.milestone,
            concepts=focus.concepts,
            completed=focus.completed,
            is_active=True,
        )
        return rows

    def snapshot(self, repos: Repositories, *, session_id: str) -> SessionSnapshot:
        session = self._session(repos, session_id)
        roadmap = self._active_roadmap(repos, session.learner_id)
        if roadmap is None:
            return SessionSnapshot(
                session_id=session.id,
                learner_id=session.learner_id,
                roadmap_status="none",
                current_tech_stack="",
                current_day=1,
                day_completed=False,
                active_node_title=None,
            )
        rows = self.milestone_progress(repos, roadmap=roadmap, learner_id=session.learner_id)
        active = next((row for row in rows if row.is_active), None)
        goal = repos.goals.get(roadmap.goal_id)
        # Reading the plan never writes: a question is only written when the
        # learner asks to be taught or asks for the next item.
        decision = self._decision(repos, session.learner_id, roadmap)
        return SessionSnapshot(
            session_id=session.id,
            learner_id=session.learner_id,
            roadmap_status="active",
            current_tech_stack=goal.statement if goal else "",
            current_day=active.milestone.position if active else 1,
            day_completed=bool(active and active.completed),
            active_node_title=active.milestone.title if active else None,
            goal_statement=goal.statement if goal else "",
            roadmap_id=roadmap.id,
            practice_item=decision_payload(
                decision, self._explanation_of(repos, decision)
            ),
        )

    def _decision(
        self,
        repos: Repositories,
        learner_id: str,
        roadmap: Optional[Roadmap],
        *,
        generate: bool = False,
    ) -> Optional[PracticeDecision]:
        if roadmap is None:
            return None
        decision = self.learning.next_decision(
            repos, learner_id=learner_id, roadmap=roadmap, now=utcnow()
        )
        if generate and decision is not None and decision.item is None:
            item = self.tutoring.ensure_item(
                repos,
                learner_id=learner_id,
                concept=decision.concept,
                mastery=repos.mastery.get(learner_id, decision.concept.id),
            )
            decision = decision.with_item(item)
        return decision

    def roadmap_payload(self, repos: Repositories, *, session_id: str) -> dict:
        """The sidebar: milestones with their concepts, where mastery sits, and
        which teaching approach the policy is using on this learner right now."""
        snapshot = self.snapshot(repos, session_id=session_id)
        if snapshot.roadmap_id is None:
            return {
                "roadmap_id": None,
                "goal": "",
                "status": "none",
                "milestones": [],
                "active_node": None,
                "current_day": snapshot.current_day,
                "day_completed": snapshot.day_completed,
                "practice_item": None,
                "teaching": None,
            }
        roadmap = repos.roadmaps.get(snapshot.roadmap_id)
        assert roadmap is not None
        rows = self.milestone_progress(
            repos, roadmap=roadmap, learner_id=snapshot.learner_id
        )
        active = next((row for row in rows if row.is_active), None)
        decision = self._decision(repos, snapshot.learner_id, roadmap)
        focus = decision.concept if decision else None
        if focus is None and active and active.concepts:
            focus = active.concepts[0].concept
        return {
            "roadmap_id": roadmap.id,
            "goal": snapshot.goal_statement,
            "status": roadmap.status,
            "milestones": [
                {
                    "id": row.milestone.id,
                    "title": row.milestone.title,
                    "description": row.milestone.description,
                    "phase": row.milestone.phase.capitalize(),
                    "order_index": row.milestone.position,
                    "completed": row.completed,
                    "is_active": row.is_active,
                    "concepts": [
                        {
                            "id": view.concept.id,
                            "slug": view.concept.slug,
                            "name": view.concept.name,
                            "mastery": view.score,
                            "band": view.band,
                            "evidence_count": view.evidence_count,
                        }
                        for view in row.concepts
                    ],
                }
                for row in rows
            ],
            "active_node": active.milestone.id if active else None,
            "current_day": snapshot.current_day,
            "day_completed": snapshot.day_completed,
            "practice_item": snapshot.practice_item,
            "teaching": (
                self.tutoring.policy_view(
                    repos, learner_id=snapshot.learner_id, concept=focus
                )
                if focus is not None
                else None
            ),
        }

    # -- the chat ----------------------------------------------------------

    def respond_stream(
        self, repos: Repositories, *, session_id: str, message: str
    ) -> ChatTurn:
        """Start a reply. Read ``tokens``, then call ``finish`` with what arrived."""
        session = self._session(repos, session_id)
        text = (message or "").strip()
        self._turn(repos, session_id, TurnRole.LEARNER, text or "(empty message)")

        roadmap = self._active_roadmap(repos, session.learner_id)
        if roadmap is None:
            return self._plan_turn(repos, session=session, text=text)

        intent = self.router.route(text)
        if intent is Intent.PROGRESS:
            return self._text_turn(
                repos,
                session=session,
                text=self._progress_text(repos, session=session, roadmap=roadmap),
            )
        if intent is Intent.DEMO:
            return self._demo_turn(repos, session=session, roadmap=roadmap, text=text)
        named = self._concept_named_in(repos, roadmap, text) if intent is Intent.EXPLAIN else None
        return self._teach_turn(repos, session=session, roadmap=roadmap, named=named)

    def respond(self, repos: Repositories, *, session_id: str, message: str) -> ChatReply:
        """The whole reply at once, for callers that do not stream."""
        turn = self.respond_stream(repos, session_id=session_id, message=message)
        body = "".join(turn.tokens)
        finished = turn.finish(body)
        return ChatReply(text=body + finished.tail, meta=finished.meta)

    def _text_turn(
        self, repos: Repositories, *, session: StudySession, text: str, meta: Optional[dict] = None
    ) -> ChatTurn:
        snapshot = self.snapshot(repos, session_id=session.id)
        payload = meta if meta is not None else _meta(snapshot)

        def finish(_body: str) -> ChatFinish:
            self._turn(repos, session.id, TurnRole.TUTOR, text)
            return ChatFinish(tail="", meta=payload)

        return ChatTurn(tokens=iter(_WORD.findall(text)), finish=finish)

    def _plan_turn(self, repos: Repositories, *, session: StudySession, text: str) -> ChatTurn:
        if len(text.split()) < 3 or text.strip().lower() in GREETINGS:
            return self._text_turn(
                repos,
                session=session,
                text=(
                    "Tell me what you want to be able to do, in one sentence, and "
                    "I'll build the roadmap from it. For example: \"I want to build "
                    "and explain a Python backend for interviews\"."
                ),
            )

        statement = text[:500]
        goal = repos.goals.add(
            Goal(
                id=new_id(),
                learner_id=session.learner_id,
                statement=statement,
                status=GoalStatus.DRAFT.value,
                created_at=utcnow(),
            )
        )
        roadmap = self.roadmaps.draft(repos, goal=goal)
        self.roadmaps.confirm(repos, roadmap=roadmap)
        roadmap = repos.roadmaps.get(roadmap.id) or roadmap

        lines = [
            f"Roadmap v{roadmap.version} is ready: {len(roadmap.milestones)} milestones "
            f"over {len(roadmap.concepts_in_order())} concepts.",
            "",
        ]
        for milestone in sorted(roadmap.milestones, key=lambda m: m.position):
            count = len(milestone.concept_ids)
            lines.append(
                f"- {milestone.title}: {count} concept{'s' if count != 1 else ''}"
            )
        lines.extend(["", "Here is the first one."])
        prefix = "\n".join(lines) + "\n\n"
        return self._teach_turn(
            repos, session=session, roadmap=roadmap, named=None, prefix=prefix
        )

    def _teach_turn(
        self,
        repos: Repositories,
        *,
        session: StudySession,
        roadmap: Roadmap,
        named: Optional[Concept],
        prefix: str = "",
    ) -> ChatTurn:
        snapshot = self.snapshot(repos, session_id=session.id)
        decision = self._decision(repos, session.learner_id, roadmap)
        concept = named or (decision.concept if decision is not None else None)
        if concept is None:
            return self._text_turn(
                repos,
                session=session,
                text="This roadmap has nothing to teach yet.",
            )

        learner_id = session.learner_id
        mastery = repos.mastery.get(learner_id, concept.id)
        teaching = self.tutoring.begin(
            repos, learner_id=learner_id, concept=concept, mastery=mastery
        )

        def tokens() -> Iterator[str]:
            if prefix:
                yield from _WORD.findall(prefix)
            yield from teaching.stream.tokens

        def finish(body: str) -> ChatFinish:
            explanation = body[len(prefix):] if prefix else body
            result = self.tutoring.complete(
                repos,
                learner_id=learner_id,
                session=teaching,
                body=explanation.strip(),
            )
            payload = _item_payload(
                concept=concept,
                item=result.item,
                mastery=mastery,
                reason="lesson",
                approach=result.explanation.approach_code,
                depth=result.explanation.depth,
                rationale=teaching.rationale,
            )
            tail = (
                f"\n\nCheck: {result.item.prompt}\n\n"
                "Answer it in your own words under the box and I'll grade it. "
                f"Taught as {approach_name(result.explanation.approach_code).lower()} "
                f"at depth {result.explanation.depth} because {_lower_first(teaching.rationale)}"
            )
            self._turn(repos, session.id, TurnRole.TUTOR, (body + tail).strip())
            return ChatFinish(tail=tail, meta=_meta(snapshot, practice_item=payload))

        return ChatTurn(tokens=tokens(), finish=finish)

    def _progress_text(
        self, repos: Repositories, *, session: StudySession, roadmap: Roadmap
    ) -> str:
        rows = self.milestone_progress(repos, roadmap=roadmap, learner_id=session.learner_id)
        views = [view for row in rows for view in row.concepts]
        mastered = [v for v in views if v.band == "mastered"]
        due = self.learning.due_concept_ids(repos, learner_id=session.learner_id, now=utcnow())
        weakest = sorted(views, key=lambda v: (v.score, v.concept.slug))[:3]
        policy = self.tutoring.policy_view(
            repos,
            learner_id=session.learner_id,
            concept=weakest[0].concept if weakest else None,
        )
        lines = [
            f"{len(mastered)} of {len(views)} concepts mastered, {len(due)} due for review now.",
            "",
            "Weakest: " + ", ".join(f"{v.concept.name} ({v.score:.2f})" for v in weakest) + ".",
            "",
            f"Teaching approach right now: {policy['chosen']['approach_name']} "
            f"at depth {policy['chosen']['depth']}. {policy['chosen']['rationale']}",
        ]
        return "\n".join(lines)

    def _demo_turn(
        self, repos: Repositories, *, session: StudySession, roadmap: Roadmap, text: str
    ) -> ChatTurn:
        snapshot = self.snapshot(repos, session_id=session.id)
        concept = self._concept_named_in(repos, roadmap, text)
        if concept is None:
            decision = self._decision(repos, session.learner_id, roadmap)
            concept = decision.concept if decision else None
        if concept is None:
            return self._text_turn(repos, session=session, text="Nothing on this roadmap to demo yet.")
        items = repos.items.items_for_concept(concept.id)
        self.demo.render(concept=concept, item=items[0] if items else None)
        meta = _meta(snapshot)
        meta["generated_code"] = True
        return self._text_turn(
            repos,
            session=session,
            text=(
                f"Here's a demo of {concept.name}. It's open in AI class, with the "
                "question on the card and the answer behind the button."
            ),
            meta=meta,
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
        session = self._session(repos, session_id)
        roadmap = self._active_roadmap(repos, session.learner_id)
        if roadmap is None:
            raise LookupError("this session has no confirmed roadmap")
        item = repos.items.get(practice_item_id)
        if item is None:
            raise LookupError(f"practice item {practice_item_id} not found")
        concept = repos.concepts.get(item.concept_id)
        if concept is None:
            raise LookupError(f"practice item {practice_item_id} points at a missing concept")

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
                following, self._explanation_of(repos, following)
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

        self._turn(repos, session_id, TurnRole.LEARNER, f"answer: {response or result.attempt.outcome}")
        self._turn(repos, session_id, TurnRole.TUTOR, message)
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

    def advance(self, repos: Repositories, *, session_id: str) -> dict:
        snapshot = self.snapshot(repos, session_id=session_id)
        if snapshot.roadmap_id is None:
            return {"success": False, "message": "There is no roadmap to advance yet."}
        roadmap = repos.roadmaps.get(snapshot.roadmap_id)
        assert roadmap is not None
        rows = self.milestone_progress(
            repos, roadmap=roadmap, learner_id=snapshot.learner_id
        )
        active = next((row for row in rows if row.is_active), None)
        if active is None:
            return {"success": False, "message": "There is no milestone in focus."}
        if not active.completed:
            short = [
                f"{view.concept.name} ({view.score:.3f})"
                for view in active.concepts
                if view.evidence_count == 0 or view.score < self.mastery_threshold
            ]
            return {
                "success": False,
                "message": (
                    f"Not yet. {len(short)} of {len(active.concepts)} concepts in "
                    f"{active.milestone.title} are below {self.mastery_threshold:.2f}: "
                    + ", ".join(short)
                    + ". Keep practising and this moves by itself."
                ),
                "remaining": short,
            }
        following = [row for row in rows if row.milestone.position > active.milestone.position]
        if not following:
            return {
                "success": True,
                "message": f"{active.milestone.title} is complete and so is every milestone after it. Well done.",
                "next_milestone_id": None,
                "next_milestone": None,
            }
        nxt = following[0]
        return {
            "success": True,
            "message": (
                f"{active.milestone.title} is complete. Next up: {nxt.milestone.title} "
                f"({len(nxt.concepts)} concepts)."
            ),
            "next_milestone_id": nxt.milestone.id,
            "next_milestone": nxt.milestone.title,
        }

    def complete_day(self, repos: Repositories, *, session_id: str) -> dict:
        snapshot = self.snapshot(repos, session_id=session_id)
        if snapshot.roadmap_id is None:
            return {"success": True, "day_completed": False, "message": "No roadmap yet."}
        roadmap = repos.roadmaps.get(snapshot.roadmap_id)
        assert roadmap is not None
        rows = self.milestone_progress(repos, roadmap=roadmap, learner_id=snapshot.learner_id)
        active = next((row for row in rows if row.is_active), None)
        if active is None:
            return {"success": True, "day_completed": False, "message": "Nothing in focus."}
        short = [
            f"{view.concept.name} ({view.score:.3f})"
            for view in active.concepts
            if view.evidence_count == 0 or view.score < self.mastery_threshold
        ]
        if short:
            message = (
                f"Still {len(short)} concepts below {self.mastery_threshold:.2f} in "
                f"{active.milestone.title}: " + ", ".join(short) + "."
            )
            return {"success": True, "day_completed": False, "message": message}
        return {
            "success": True,
            "day_completed": True,
            "message": f"{active.milestone.title} is complete. Next milestone is unlocked.",
        }

    # -- demos and news ----------------------------------------------------

    def demo_for(
        self, repos: Repositories, *, session_id: str, concept_slug: Optional[str] = None
    ) -> Optional[dict]:
        session = self._session(repos, session_id)
        roadmap = self._active_roadmap(repos, session.learner_id)
        concept = None
        if concept_slug:
            concept = repos.concepts.get_by_slug(concept_slug)
        if concept is None and roadmap is not None:
            decision = self._decision(repos, session.learner_id, roadmap)
            concept = decision.concept if decision else None
        if concept is None:
            return None
        items = repos.items.items_for_concept(concept.id)
        demo = self.demo.render(concept=concept, item=items[0] if items else None)
        return {
            "component_type": demo.component_type,
            "code": demo.code,
            "title": demo.title,
            "description": demo.description,
            "source": demo.source,
        }

    def news_for(self, repos: Repositories, *, session_id: str) -> dict:
        session = self._session(repos, session_id)
        roadmap = self._active_roadmap(repos, session.learner_id)
        concepts: list[Concept] = []
        if roadmap is not None:
            rows = self.milestone_progress(
                repos, roadmap=roadmap, learner_id=session.learner_id
            )
            active = next((row for row in rows if row.is_active), None)
            concepts = [view.concept for view in (active.concepts if active else [])]
            if not concepts:
                concepts = list(repos.concepts.by_ids(roadmap.concepts_in_order()).values())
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

    # -- helpers -----------------------------------------------------------

    def _turn(
        self, repos: Repositories, session_id: str, role: TurnRole, content: str
    ) -> None:
        from sia.models.entities import Turn

        try:
            repos.study_sessions.add_turn(
                Turn.of(
                    session_id=session_id,
                    role=role,
                    content=content[:8000],
                    at=utcnow(),
                    new_id=new_id(),
                )
            )
        except ValueError:  # empty turn: nothing to store
            pass

    @staticmethod
    def _explanation_of(repos: Repositories, decision: Optional[PracticeDecision]):
        if decision is None or decision.item is None or not decision.item.explanation_id:
            return None
        return repos.explanations.get(decision.item.explanation_id)

    def _concept_named_in(
        self, repos: Repositories, roadmap: Roadmap, text: str
    ) -> Optional[Concept]:
        lowered = text.lower()
        for concept in repos.concepts.by_ids(roadmap.concepts_in_order()).values():
            if concept.slug in lowered or concept.name.lower() in lowered:
                return concept
        return None


def _lower_first(text: str) -> str:
    return text[:1].lower() + text[1:] if text else text


def _concept_progress(concept: Concept, state: Optional[MasteryState]) -> ConceptProgress:
    score = state.score if state else 0.0
    evidence = state.evidence_count if state else 0
    return ConceptProgress(
        concept=concept,
        score=score,
        band=band_for(score, evidence).value,
        evidence_count=evidence,
        last_attempt_at=state.last_attempt_at if state else None,
    )


def _item_payload(
    *,
    concept: Concept,
    item,
    mastery: Optional[MasteryState],
    reason: str,
    approach: str = "",
    depth: int = 0,
    rationale: str = "",
) -> Optional[dict]:
    if item is None:
        return None
    score = mastery.score if mastery else 0.0
    evidence = mastery.evidence_count if mastery else 0
    return {
        "id": item.id,
        "prompt": item.prompt,
        "difficulty": item.difficulty,
        "concept": concept.name,
        "concept_slug": concept.slug,
        "mastery": score,
        "reason": reason,
        "approach": approach,
        "approach_name": approach_name(approach) if approach else "",
        "depth": depth,
        "rationale": rationale,
        "explanation": (
            f"{concept.name} was chosen because it is "
            f"{_REASON_TEXT.get(reason, reason)} "
            f"(mastery {score:.2f}, {evidence} "
            f"{'attempt' if evidence == 1 else 'attempts'} so far)."
        ),
    }


def decision_payload(
    decision: Optional[PracticeDecision], explanation=None
) -> Optional[dict]:
    if decision is None or decision.item is None:
        return None
    return {
        "id": decision.item.id,
        "prompt": decision.item.prompt,
        "difficulty": decision.item.difficulty,
        "concept": decision.concept.name,
        "concept_slug": decision.concept.slug,
        "mastery": decision.mastery,
        "reason": decision.reason,
        "approach": explanation.approach_code if explanation else "",
        "approach_name": (
            approach_name(explanation.approach_code) if explanation else ""
        ),
        "depth": explanation.depth if explanation else 0,
        "rationale": explanation.rationale if explanation else "",
        "explanation": (
            f"{decision.concept.name} was chosen because it is "
            f"{_REASON_TEXT.get(decision.reason, decision.reason)} "
            f"(mastery {decision.mastery:.2f}, {decision.evidence_count} "
            f"{'attempt' if decision.evidence_count == 1 else 'attempts'} so far)."
        ),
    }


_REASON_TEXT = {
    "due_review": "a review that is due, lowest mastery first",
    "frontier": "the weakest concept whose prerequisites are met",
    "maintenance": "the weakest concept overall, because nothing is due",
    "lesson": "the concept you are on",
}


def _practice_line(payload: dict) -> str:
    return (
        f"Next up: {payload['concept']}.\n\n"
        f"{payload['prompt']}\n"
        f"(difficulty {payload['difficulty']} of 5)\n\n"
        f"Why this one: {payload['explanation']}"
    )


def _meta(snapshot: SessionSnapshot, practice_item: Optional[dict] = None) -> dict:
    item = practice_item if practice_item is not None else snapshot.practice_item
    return {
        "roadmap_status": snapshot.roadmap_status,
        "active_node_title": snapshot.active_node_title,
        "current_tech_stack": snapshot.current_tech_stack,
        "current_day": snapshot.current_day,
        "day_completed": snapshot.day_completed,
        "generated_code": False,
        "news_data": None,
        "practice_item": item,
    }
