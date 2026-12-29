from __future__ import annotations

from typing import Optional

from sia.models.entities import (
    Roadmap,
    StudySession,
)
from sia.models.repositories import Repositories
from sia.models.value_objects import (
    GoalStatus,
    new_id,
    utcnow,
)
from sia.services.application import LearningService
from sia.services.planner import PracticeDecision
from sia.services.tutoring import TutoringService

from .study_payloads import (
    _concept_progress,
    decision_payload,
)
from .study_types import (
    MilestoneProgress,
    SessionSnapshot,
)


class StudyProgress:
    def __init__(
        self,
        learning: LearningService,
        tutoring: TutoringService,
        mastery_threshold: float,
    ):
        self.learning = learning
        self.tutoring = tutoring
        self.mastery_threshold = mastery_threshold

    # -- sessions ----------------------------------------------------------

    def start_or_resume(
        self, repos: Repositories, *, session_id: Optional[str], user_name: str
    ) -> StudySession:
        """Resume a browser session, or open one for the learner behind a handle."""
        if session_id:
            existing = repos.study_sessions.get(session_id)
            if existing is not None:
                return existing
        if repos.accounts.subject:
            learner_id = repos.accounts.learner
            if not learner_id:
                from sia.models.entities import Learner

                learner_id = new_id()
                repos.learners.add(
                    Learner(
                        id=learner_id, handle="Learner-" + new_id(), created_at=utcnow()
                    )
                )
                repos.accounts.bind(learner_id)
            return repos.study_sessions.add(
                StudySession(id=new_id(), learner_id=learner_id, started_at=utcnow())
            )
        handle = (user_name or "Learner").strip()[:120] or "Learner"
        if handle == "Learner":
            handle = "Learner-" + new_id()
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

    def _active_roadmap(
        self, repos: Repositories, learner_id: str
    ) -> Optional[Roadmap]:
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
                    milestone=milestone,
                    concepts=views,
                    completed=completed,
                    is_active=False,
                )
            )
        if not rows:
            return rows

        # The milestone in focus is the first unfinished one. A finished
        # milestone keeps the focus until the learner starts the next one, so
        # "milestone complete" is a state they can actually see and act on
        # rather than a moment that passes in the same response.
        index = next(
            (i for i, row in enumerate(rows) if not row.completed), len(rows) - 1
        )
        if index > 0:
            previous = rows[index - 1]
            finished_at = max(
                (
                    view.last_attempt_at
                    for view in previous.concepts
                    if view.last_attempt_at
                ),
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
        rows = self.milestone_progress(
            repos, roadmap=roadmap, learner_id=session.learner_id
        )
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
        following = [
            row for row in rows if row.milestone.position > active.milestone.position
        ]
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
            return {
                "success": True,
                "day_completed": False,
                "message": "No roadmap yet.",
            }
        roadmap = repos.roadmaps.get(snapshot.roadmap_id)
        assert roadmap is not None
        rows = self.milestone_progress(
            repos, roadmap=roadmap, learner_id=snapshot.learner_id
        )
        active = next((row for row in rows if row.is_active), None)
        if active is None:
            return {
                "success": True,
                "day_completed": False,
                "message": "Nothing in focus.",
            }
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

    @staticmethod
    def _explanation_of(repos: Repositories, decision: Optional[PracticeDecision]):
        if (
            decision is None
            or decision.item is None
            or not decision.item.explanation_id
        ):
            return None
        return repos.explanations.get(decision.item.explanation_id)
