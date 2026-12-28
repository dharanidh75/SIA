from __future__ import annotations

import re
from typing import Iterator, Optional

from sia.models.entities import (
    Concept,
    Goal,
    Roadmap,
    StudySession,
)
from sia.models.repositories import Repositories
from sia.models.value_objects import (
    GoalStatus,
    TurnRole,
    new_id,
    utcnow,
)
from sia.services.application import RoadmapService
from sia.services.orchestrator import Intent, TurnRouter
from sia.services.ports import DemoPort
from sia.services.teaching import approach_name

from .study_payloads import (
    _item_payload,
    _lower_first,
    _meta,
)
from .study_progress import StudyProgress
from .study_types import (
    ChatFinish,
    ChatReply,
    ChatTurn,
)

GREETINGS = {
    "hi",
    "hii",
    "hey",
    "hello",
    "yo",
    "hlo",
    "hai",
    "sup",
    "good morning",
    "good evening",
    "good afternoon",
    "test",
}

_WORD = re.compile(r"\s*\S+\s*")


def record_turn(
    repos: Repositories, session_id: str, role: TurnRole, content: str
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


class Conversation:
    def __init__(
        self,
        progress: StudyProgress,
        roadmaps: RoadmapService,
        demo: DemoPort,
        router: TurnRouter,
    ):
        self.progress = progress
        self.learning = progress.learning
        self.tutoring = progress.tutoring
        self.roadmaps = roadmaps
        self.demo = demo
        self.router = router

    # -- the chat ----------------------------------------------------------

    def respond_stream(
        self, repos: Repositories, *, session_id: str, message: str
    ) -> ChatTurn:
        """Start a reply. Read ``tokens``, then call ``finish`` with what arrived."""
        session = self.progress._session(repos, session_id)
        text = (message or "").strip()
        record_turn(repos, session_id, TurnRole.LEARNER, text or "(empty message)")

        roadmap = self.progress._active_roadmap(repos, session.learner_id)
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
        named = (
            self._concept_named_in(repos, roadmap, text)
            if intent is Intent.EXPLAIN
            else None
        )
        return self._teach_turn(repos, session=session, roadmap=roadmap, named=named)

    def respond(
        self, repos: Repositories, *, session_id: str, message: str
    ) -> ChatReply:
        """The whole reply at once, for callers that do not stream."""
        turn = self.respond_stream(repos, session_id=session_id, message=message)
        body = "".join(turn.tokens)
        finished = turn.finish(body)
        return ChatReply(text=body + finished.tail, meta=finished.meta)

    def _text_turn(
        self,
        repos: Repositories,
        *,
        session: StudySession,
        text: str,
        meta: Optional[dict] = None,
    ) -> ChatTurn:
        payload = (
            meta
            if meta is not None
            else _meta(self.progress.snapshot(repos, session_id=session.id))
        )

        def finish(_body: str) -> ChatFinish:
            record_turn(repos, session.id, TurnRole.TUTOR, text)
            return ChatFinish(tail="", meta=payload)

        return ChatTurn(tokens=iter(_WORD.findall(text)), finish=finish)

    def _plan_turn(
        self, repos: Repositories, *, session: StudySession, text: str
    ) -> ChatTurn:
        if len(text.split()) < 3 or text.strip().lower() in GREETINGS:
            return self._text_turn(
                repos,
                session=session,
                text=(
                    "Tell me what you want to be able to do, in one sentence, and "
                    "I'll build the roadmap from it. For example: \"I want to build "
                    'and explain a Python backend for interviews".'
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
        snapshot = self.progress.snapshot(repos, session_id=session.id)
        decision = self.progress._decision(repos, session.learner_id, roadmap)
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
            explanation = body[len(prefix) :] if prefix else body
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
            record_turn(repos, session.id, TurnRole.TUTOR, (body + tail).strip())
            return ChatFinish(
                tail=tail,
                meta={
                    **_meta(snapshot, practice_item=payload),
                    "lesson_source": teaching.stream.source,
                    "question_source": result.question_source,
                },
            )

        return ChatTurn(tokens=tokens(), finish=finish)

    def _progress_text(
        self, repos: Repositories, *, session: StudySession, roadmap: Roadmap
    ) -> str:
        rows = self.progress.milestone_progress(
            repos, roadmap=roadmap, learner_id=session.learner_id
        )
        views = [view for row in rows for view in row.concepts]
        mastered = [v for v in views if v.band == "mastered"]
        due = self.learning.due_concept_ids(
            repos, learner_id=session.learner_id, now=utcnow()
        )
        weakest = sorted(views, key=lambda v: (v.score, v.concept.slug))[:3]
        policy = self.tutoring.policy_view(
            repos,
            learner_id=session.learner_id,
            concept=weakest[0].concept if weakest else None,
        )
        lines = [
            f"{len(mastered)} of {len(views)} concepts mastered, {len(due)} due for review now.",
            "",
            "Weakest: "
            + ", ".join(f"{v.concept.name} ({v.score:.2f})" for v in weakest)
            + ".",
            "",
            f"Teaching approach right now: {policy['chosen']['approach_name']} "
            f"at depth {policy['chosen']['depth']}. {policy['chosen']['rationale']}",
        ]
        return "\n".join(lines)

    def _demo_turn(
        self, repos: Repositories, *, session: StudySession, roadmap: Roadmap, text: str
    ) -> ChatTurn:
        snapshot = self.progress.snapshot(repos, session_id=session.id)
        concept = self._concept_named_in(repos, roadmap, text)
        if concept is None:
            decision = self.progress._decision(repos, session.learner_id, roadmap)
            concept = decision.concept if decision else None
        if concept is None:
            return self._text_turn(
                repos, session=session, text="Nothing on this roadmap to demo yet."
            )
        demo = self._render(repos, concept, session.learner_id)
        meta = _meta(snapshot)
        meta["generated_code"] = True
        meta["demo"] = demo
        return self._text_turn(
            repos,
            session=session,
            text=(
                f"Here's a demo of {concept.name}. It's open in AI class, with the "
                "question on the card and the answer under Show the answer."
            ),
            meta=meta,
        )

    def demo_for(
        self,
        repos: Repositories,
        *,
        session_id: str,
        concept_slug: Optional[str] = None,
    ) -> Optional[dict]:
        session = self.progress._session(repos, session_id)
        roadmap = self.progress._active_roadmap(repos, session.learner_id)
        concept = None
        if concept_slug:
            concept = repos.concepts.get_by_slug(concept_slug)
        if concept is None and roadmap is not None:
            decision = self.progress._decision(repos, session.learner_id, roadmap)
            concept = decision.concept if decision else None
        if concept is None:
            return None
        return self._render(repos, concept, session.learner_id)

    def _render(self, repos, concept, learner_id):
        items = repos.items.items_for_concept(concept.id, learner_id)
        demo = self.demo.render(concept=concept, item=items[0] if items else None)
        return {
            "component_type": demo.component_type,
            "code": demo.code,
            "title": demo.title,
            "description": demo.description,
            "source": demo.source,
            "card": demo.card,
            "concept_slug": concept.slug,
        }

    def _concept_named_in(
        self, repos: Repositories, roadmap: Roadmap, text: str
    ) -> Optional[Concept]:
        lowered = text.lower()
        for concept in repos.concepts.by_ids(roadmap.concepts_in_order()).values():
            if concept.slug in lowered or concept.name.lower() in lowered:
                return concept
        return None
