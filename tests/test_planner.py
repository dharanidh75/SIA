"""The planner: priority order, prerequisite gating, determinism."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from sia.models.entities import Concept, MasteryState, PracticeItem, ReviewCard
from sia.services.planner import AdaptivePlanner

NOW = datetime(2026, 12, 26, 9, 0, 0)


def concept(slug: str) -> Concept:
    return Concept(id=f"id-{slug}", slug=slug, name=slug.title())


def item(slug: str, difficulty: int = 2, suffix: str = "") -> PracticeItem:
    return PracticeItem(
        id=f"item-{slug}{suffix}",
        concept_id=f"id-{slug}",
        prompt=f"prompt {slug}{suffix}",
        answer="answer",
        difficulty=difficulty,
    )


def state(slug: str, score: float, evidence: int = 3) -> MasteryState:
    return MasteryState(
        learner_id="L", concept_id=f"id-{slug}", score=score, evidence_count=evidence
    )


@pytest.fixture
def planner() -> AdaptivePlanner:
    return AdaptivePlanner(prerequisite_threshold=0.6, mastery_threshold=0.8)


def test_a_concept_with_no_question_yet_is_still_a_candidate(planner):
    """There is no question bank, so the planner cannot require a stored item."""
    decision = planner.choose(
        concepts={"id-a": concept("a")},
        roadmap_concept_ids=["id-a"],
        mastery={},
        cards={},
        items_by_concept={},
        prerequisites={},
        attempt_counts={},
        now=NOW,
    )
    assert decision is not None
    assert decision.concept.slug == "a"
    assert decision.item is None, "the tutor still has to write the question"


def test_serves_the_lowest_mastery_frontier_concept(planner):
    decision = planner.choose(
        concepts={"id-a": concept("a"), "id-b": concept("b")},
        roadmap_concept_ids=["id-a", "id-b"],
        mastery={"id-a": state("a", 0.5), "id-b": state("b", 0.2)},
        cards={},
        items_by_concept={"id-a": [item("a")], "id-b": [item("b")]},
        prerequisites={},
        attempt_counts={},
        now=NOW,
    )
    assert decision is not None
    assert decision.concept.slug == "b"
    assert decision.reason == "frontier"


def test_never_serves_a_concept_whose_prerequisite_is_unmet(planner):
    decision = planner.choose(
        concepts={"id-a": concept("a"), "id-b": concept("b")},
        roadmap_concept_ids=["id-a", "id-b"],
        mastery={"id-a": state("a", 0.1), "id-b": state("b", 0.0, evidence=0)},
        cards={},
        items_by_concept={"id-a": [item("a")], "id-b": [item("b")]},
        prerequisites={"id-b": {"id-a"}},
        attempt_counts={},
        now=NOW,
    )
    assert decision is not None
    assert decision.concept.slug == "a", "b depends on a, so a must come first"


def test_unlocks_the_dependent_once_the_prerequisite_is_met(planner):
    decision = planner.choose(
        concepts={"id-a": concept("a"), "id-b": concept("b")},
        roadmap_concept_ids=["id-a", "id-b"],
        mastery={"id-a": state("a", 0.85), "id-b": state("b", 0.0, evidence=0)},
        cards={},
        items_by_concept={"id-a": [item("a")], "id-b": [item("b")]},
        prerequisites={"id-b": {"id-a"}},
        attempt_counts={},
        now=NOW,
    )
    assert decision is not None
    assert decision.concept.slug == "b"
    assert decision.reason == "frontier"


def test_due_review_beats_a_weak_frontier_concept(planner):
    decision = planner.choose(
        concepts={"id-a": concept("a"), "id-b": concept("b")},
        roadmap_concept_ids=["id-a", "id-b"],
        mastery={"id-a": state("a", 0.9), "id-b": state("b", 0.1)},
        cards={
            "id-a": ReviewCard(
                learner_id="L", concept_id="id-a", due_at=NOW - timedelta(days=1),
                interval_days=2.0,
            )
        },
        items_by_concept={"id-a": [item("a")], "id-b": [item("b")]},
        prerequisites={},
        attempt_counts={},
        now=NOW,
    )
    assert decision is not None
    assert decision.concept.slug == "a"
    assert decision.reason == "due_review"
    assert decision.due_at == NOW - timedelta(days=1)


def test_mastered_concepts_are_not_served_as_frontier(planner):
    decision = planner.choose(
        concepts={"id-a": concept("a"), "id-b": concept("b")},
        roadmap_concept_ids=["id-a", "id-b"],
        mastery={"id-a": state("a", 0.95), "id-b": state("b", 0.95)},
        cards={},
        items_by_concept={"id-a": [item("a")], "id-b": [item("b")]},
        prerequisites={},
        attempt_counts={},
        now=NOW,
    )
    assert decision is not None
    assert decision.reason == "maintenance"


def test_choice_is_deterministic_for_ties(planner):
    kwargs = dict(
        concepts={"id-a": concept("a"), "id-b": concept("b")},
        roadmap_concept_ids=["id-b", "id-a"],
        mastery={},
        cards={},
        items_by_concept={"id-a": [item("a")], "id-b": [item("b")]},
        prerequisites={},
        attempt_counts={},
        now=NOW,
    )
    first = planner.choose(**kwargs)
    second = planner.choose(**kwargs)
    assert first is not None and second is not None
    assert first.concept.slug == second.concept.slug == "a"


def test_item_selection_prefers_the_least_attempted_then_easiest(planner):
    items = [item("a", difficulty=1, suffix="-1"), item("a", difficulty=3, suffix="-3")]
    decision = planner.choose(
        concepts={"id-a": concept("a")},
        roadmap_concept_ids=["id-a"],
        mastery={},
        cards={},
        items_by_concept={"id-a": items},
        prerequisites={},
        attempt_counts={"item-a-1": 2, "item-a-3": 0},
        now=NOW,
    )
    assert decision is not None
    assert decision.item.id == "item-a-3"


def test_decision_carries_the_reasoning(planner):
    decision = planner.choose(
        concepts={"id-a": concept("a")},
        roadmap_concept_ids=["id-a"],
        mastery={"id-a": state("a", 0.3, evidence=4)},
        cards={},
        items_by_concept={"id-a": [item("a")]},
        prerequisites={},
        attempt_counts={},
        now=NOW,
    )
    assert decision is not None
    assert decision.mastery == 0.3
    assert decision.evidence_count == 4
