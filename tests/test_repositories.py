"""Repositories: round trips, constraints, and that entities come back intact."""

from __future__ import annotations

from datetime import datetime

import pytest
from sqlalchemy.exc import IntegrityError

from sia.db.migrate import apply_migrations
from sia.db.seed import seed
from sia.db.session import build_engine, build_session_factory
from sia.models.entities import Concept, Goal, Learner, MasteryState, Roadmap
from sia.models.repositories import Repositories
from sia.models.value_objects import new_id


@pytest.fixture
def repos(tmp_path):
    url = f"sqlite:///{tmp_path / 'repo.db'}"
    apply_migrations(url)
    factory = build_session_factory(build_engine(url))
    session = factory()
    yield Repositories(session)
    session.close()


@pytest.fixture
def seeded(repos):
    seed(repos.session)
    return repos


def test_seed_is_idempotent(seeded):
    first = seed(seeded.session)
    second = seed(seeded.session)
    assert first == {"concepts": 0, "practice_items": 0} or first["concepts"] == 0
    assert second == {"concepts": 0, "practice_items": 0}
    assert len(seeded.concepts.all()) == 9


def test_learner_round_trip(repos):
    learner = repos.learners.add(Learner(id=new_id(), handle="dharani", created_at=datetime(2026, 12, 26)))
    repos.commit()
    fetched = repos.learners.get(learner.id)
    assert fetched is not None
    assert fetched.handle == "dharani"


def test_duplicate_handle_is_rejected(repos):
    repos.learners.add(Learner(id=new_id(), handle="dup", created_at=datetime(2026, 12, 26)))
    with pytest.raises(IntegrityError):
        repos.learners.add(Learner(id=new_id(), handle="dup", created_at=datetime(2026, 12, 26)))
    repos.rollback()


def test_concept_slug_is_unique(repos):
    repos.concepts.add(Concept(id=new_id(), slug="sql", name="SQL"))
    with pytest.raises(IntegrityError):
        repos.concepts.add(Concept(id=new_id(), slug="sql", name="SQL again"))
    repos.rollback()


def test_mastery_save_inserts_then_updates(seeded):
    learner = seeded.learners.add(Learner(id=new_id(), handle="x", created_at=datetime(2026, 12, 26)))
    concept = seeded.concepts.get_by_slug("python-core")
    state = MasteryState(learner_id=learner.id, concept_id=concept.id, score=0.4, evidence_count=1)
    seeded.mastery.save(state)

    stored = seeded.mastery.get(learner.id, concept.id)
    assert stored.score == 0.4
    assert stored.evidence_count == 1

    state.score = 0.7
    state.evidence_count = 2
    seeded.mastery.save(state)
    assert seeded.mastery.get(learner.id, concept.id).score == 0.7


def test_prerequisites_come_back_as_a_graph(seeded):
    graph = seeded.concepts.prerequisites()
    fastapi = seeded.concepts.get_by_slug("fastapi")
    prerequisites = {seeded.concepts.get(pid).slug for pid in graph[fastapi.id]}
    assert prerequisites == {"http-fundamentals", "python-core"}


def test_roadmap_round_trip_keeps_milestone_order(seeded, ):
    learner = seeded.learners.add(Learner(id=new_id(), handle="y", created_at=datetime(2026, 12, 26)))
    goal = seeded.goals.add(
        Goal(id=new_id(), learner_id=learner.id, statement="learn", status="draft",
             created_at=datetime(2026, 12, 26))
    )
    roadmap = Roadmap(id=new_id(), goal_id=goal.id, version=1, status="draft")
    from sia.models.entities import Milestone

    roadmap.milestones.append(
        Milestone(id=new_id(), roadmap_id=roadmap.id, title="One", description="",
                  phase="foundational", position=1,
                  concept_ids=[seeded.concepts.get_by_slug("python-core").id])
    )
    roadmap.milestones.append(
        Milestone(id=new_id(), roadmap_id=roadmap.id, title="Two", description="",
                  phase="intermediate", position=2,
                  concept_ids=[seeded.concepts.get_by_slug("async-io").id])
    )
    seeded.roadmaps.add(roadmap)

    fetched = seeded.roadmaps.get(roadmap.id)
    assert [milestone.title for milestone in fetched.milestones] == ["One", "Two"]
    assert len(fetched.concepts_in_order()) == 2
    assert seeded.roadmaps.next_version(goal.id) == 2
