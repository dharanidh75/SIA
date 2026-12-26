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
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from sia.models.entities import Concept, Goal, MasteryState, Milestone, Roadmap, StudySession
from sia.models.repositories import Repositories
from sia.models.value_objects import GoalStatus, Outcome, TurnRole, band_for, new_id, utcnow
from sia.services.application import LearningService, RoadmapService
from sia.services.llm import ScriptedDemoRenderer
from sia.services.orchestrator import Intent, TurnRouter
from sia.services.planner import PracticeDecision
from sia.services.ports import DemoPort, NewsPort, TutorPort

GREETINGS = {
    "hi", "hii", "hey", "hello", "yo", "hlo", "hai", "sup",
    "good morning", "good evening", "good afternoon", "test",
}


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


class CompanionService:
    def __init__(
        self,
        *,
        learning: LearningService,
        roadmaps: RoadmapService,
        tutor: TutorPort,
        demo: DemoPort,
        news: NewsPort,
        mastery_threshold: float = 0.80,
        router: Optional[TurnRouter] = None,
    ) -> None:
        self.learning = learning
        self.roadmaps = roadmaps
        self.tutor = tutor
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
            practice_item=decision_payload(decision),
        )

    def _decision(
        self, repos: Repositories, learner_id: str, roadmap: Optional[Roadmap], now=None
    ) -> Optional[PracticeDecision]:
        if roadmap is None:
            return None
        return self.learning.next_decision(
            repos, learner_id=learner_id, roadmap=roadmap, now=now or utcnow()
        )

    def roadmap_payload(self, repos: Repositories, *, session_id: str) -> dict:
        """The sidebar: milestones with their concepts and where mastery sits."""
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
            }
        roadmap = repos.roadmaps.get(snapshot.roadmap_id)
        assert roadmap is not None
        rows = self.milestone_progress(
            repos, roadmap=roadmap, learner_id=snapshot.learner_id
        )
        active = next((row for row in rows if row.is_active), None)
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
        }

    # -- the chat ----------------------------------------------------------

    def respond(self, repos: Repositories, *, session_id: str, message: str) -> ChatReply:
        session = self._session(repos, session_id)
        learner_id = session.learner_id
        text = (message or "").strip()
        self._turn(repos, session_id, TurnRole.LEARNER, text or "(empty message)")

        roadmap = self._active_roadmap(repos, learner_id)
        if roadmap is None:
            return self._start_plan(repos, session=session, text=text)

        intent = self.router.route(text)
        if intent is Intent.DEMO:
            reply = self._demo_reply(repos, session=session, roadmap=roadmap, text=text)
        elif intent is Intent.EXPLAIN:
            reply = self._explain_reply(repos, session=session, roadmap=roadmap, text=text)
        elif intent is Intent.PROGRESS:
            reply = self._progress_reply(repos, session=session, roadmap=roadmap)
        else:
            reply = self._practice_reply(repos, session=session, roadmap=roadmap)

        self._turn(repos, session_id, TurnRole.TUTOR, reply.text)
        return reply

    def _start_plan(self, repos: Repositories, *, session: StudySession, text: str) -> ChatReply:
        snapshot = self.snapshot(repos, session_id=session.id)
        if len(text.split()) < 3 or text.strip().lower() in GREETINGS:
            reply = ChatReply(
                text=(
                    "Tell me what you want to be able to do, in one sentence, and "
                    "I'll build the roadmap from it. For example: \"I want to build "
                    "and explain a Python backend for interviews\"."
                ),
                meta=_meta(snapshot),
            )
            self._turn(repos, session.id, TurnRole.TUTOR, reply.text)
            return reply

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

        refreshed = self.snapshot(repos, session_id=session.id)
        decision = self._decision(repos, session.learner_id, repos.roadmaps.get(roadmap.id))
        lines = [
            f"Roadmap v{roadmap.version} is ready: {len(roadmap.milestones)} milestones "
            f"over {len(roadmap.concepts_in_order())} concepts.",
            "",
        ]
        for milestone in sorted(roadmap.milestones, key=lambda m: m.position):
            lines.append(f"- {milestone.title}: {len(milestone.concept_ids)} concepts")
        lines.append("")
        if decision is not None:
            lines.append(_practice_line(decision))
        reply = ChatReply(text="\n".join(lines), meta=_meta(refreshed, decision))
        self._turn(repos, session.id, TurnRole.TUTOR, reply.text)
        return reply

    def _practice_reply(
        self, repos: Repositories, *, session: StudySession, roadmap: Roadmap
    ) -> ChatReply:
        snapshot = self.snapshot(repos, session_id=session.id)
        decision = self._decision(repos, session.learner_id, roadmap)
        if decision is None:
            text = "This roadmap has no practice items left. Nothing to serve."
        else:
            text = _practice_line(decision)
        return ChatReply(text=text, meta=_meta(snapshot, decision))

    def _explain_reply(
        self, repos: Repositories, *, session: StudySession, roadmap: Roadmap, text: str
    ) -> ChatReply:
        snapshot = self.snapshot(repos, session_id=session.id)
        concept = self._concept_named_in(repos, roadmap, text)
        if concept is None:
            decision = self._decision(repos, session.learner_id, roadmap)
            concept = decision.concept if decision else None
        if concept is None:
            return ChatReply(text="Nothing on this roadmap to explain yet.", meta=_meta(snapshot))
        mastery = repos.mastery.get(session.learner_id, concept.id)
        lesson = self.tutor.explain(concept=concept, mastery=mastery)
        return ChatReply(text=lesson.body, meta=_meta(snapshot))

    def _demo_reply(
        self, repos: Repositories, *, session: StudySession, roadmap: Roadmap, text: str
    ) -> ChatReply:
        snapshot = self.snapshot(repos, session_id=session.id)
        concept = self._concept_named_in(repos, roadmap, text)
        if concept is None:
            decision = self._decision(repos, session.learner_id, roadmap)
            concept = decision.concept if decision else None
        if concept is None:
            return ChatReply(text="Nothing on this roadmap to demo yet.", meta=_meta(snapshot))
        items = repos.items.items_for_concept(concept.id)
        demo = self.demo.render(concept=concept, item=items[0] if items else None)
        meta = _meta(snapshot)
        meta["generated_code"] = True
        return ChatReply(
            text=(
                f"Here's a demo of {concept.name}. It's open in AI class, with the "
                "question on the card and the answer behind the button."
            ),
            meta=meta,
        )

    def _progress_reply(
        self, repos: Repositories, *, session: StudySession, roadmap: Roadmap
    ) -> ChatReply:
        snapshot = self.snapshot(repos, session_id=session.id)
        rows = self.milestone_progress(repos, roadmap=roadmap, learner_id=session.learner_id)
        views = [view for row in rows for view in row.concepts]
        mastered = [v for v in views if v.band == "mastered"]
        due = self.learning.due_concept_ids(repos, learner_id=session.learner_id, now=utcnow())
        weakest = sorted(views, key=lambda v: (v.score, v.concept.slug))[:3]
        decision = self._decision(repos, session.learner_id, roadmap)
        lines = [
            f"{len(mastered)} of {len(views)} concepts mastered, {len(due)} due for review now.",
            "",
            "Weakest: " + ", ".join(f"{v.concept.name} ({v.score:.2f})" for v in weakest) + ".",
        ]
        if decision is not None:
            lines.extend(["", _practice_line(decision)])
        return ChatReply(text="\n".join(lines), meta=_meta(snapshot, decision))

    # -- writing -----------------------------------------------------------

    def record_answer(
        self,
        repos: Repositories,
        *,
        session_id: str,
        practice_item_id: str,
        outcome: str,
        response: str = "",
        latency_ms: int = 0,
    ) -> AnswerResult:
        session = self._session(repos, session_id)
        roadmap = self._active_roadmap(repos, session.learner_id)
        if roadmap is None:
            raise LookupError("this session has no confirmed roadmap")
        item = repos.items.get(practice_item_id)
        if item is None:
            raise LookupError(f"practice item {practice_item_id} not found")

        result = self.learning.record_attempt(
            repos,
            learner_id=session.learner_id,
            item=item,
            outcome=Outcome.parse(outcome),
            response_text=response,
            latency_ms=latency_ms,
            at=utcnow(),
            roadmap=roadmap,
        )
        following = result.next
        lines = [
            f"Recorded: {result.attempt.outcome}. {result.concept.name} is now "
            f"{result.mastery.score:.2f} ({result.mastery.band.value}), next review in "
            f"{result.card.interval_days:g} day(s).",
        ]
        if following is not None:
            lines.extend(["", _practice_line(following)])
        message = "\n".join(lines)
        self._turn(repos, session_id, TurnRole.LEARNER, f"answer: {result.attempt.outcome}")
        self._turn(repos, session_id, TurnRole.TUTOR, message)
        return AnswerResult(
            attempt_id=result.attempt.id,
            concept_name=result.concept.name,
            outcome=result.attempt.outcome,
            mastery=result.mastery.score,
            band=result.mastery.band.value,
            interval_days=result.card.interval_days,
            due_at=result.card.due_at,
            message=message,
            next_item=decision_payload(following),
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

    def _concept_named_in(
        self, repos: Repositories, roadmap: Roadmap, text: str
    ) -> Optional[Concept]:
        lowered = text.lower()
        for concept in repos.concepts.by_ids(roadmap.concepts_in_order()).values():
            if concept.slug in lowered or concept.name.lower() in lowered:
                return concept
        return None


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


def decision_payload(decision: Optional[PracticeDecision]) -> Optional[dict]:
    if decision is None:
        return None
    return {
        "id": decision.item.id,
        "prompt": decision.item.prompt,
        "difficulty": decision.item.difficulty,
        "concept": decision.concept.name,
        "concept_slug": decision.concept.slug,
        "mastery": decision.mastery,
        "reason": decision.reason,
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
}


def _practice_line(decision: PracticeDecision) -> str:
    return (
        f"Next up: {decision.concept.name}.\n\n"
        f"{decision.item.prompt}\n"
        f"(difficulty {decision.item.difficulty} of 5)\n\n"
        f"Why this one: {decision_payload(decision)['explanation']}\n\n"
        "Answer it with the buttons under the box and I'll record how you did."
    )


def _meta(snapshot: SessionSnapshot, decision: Optional[PracticeDecision] = None) -> dict:
    item = decision_payload(decision) if decision is not None else snapshot.practice_item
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
