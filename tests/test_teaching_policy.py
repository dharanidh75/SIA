"""The teaching policy: which shape to teach in, and why.

A pure function of (approach totals, band), so it is tested without a model, a
database or a network.
"""

from __future__ import annotations

import pytest

from sia.models.value_objects import MasteryBand, TeachingApproach
from sia.services.teaching import (
    APPROACH_CATALOG,
    TeachingPolicy,
    scoped_totals,
)


@pytest.fixture
def policy() -> TeachingPolicy:
    return TeachingPolicy(prior=0.5, prior_weight=2.0)


def test_the_catalog_covers_every_approach_once():
    codes = [spec.code for spec in APPROACH_CATALOG]
    assert len(codes) == len(set(codes))
    assert set(codes) == {approach.value for approach in TeachingApproach}


def test_a_learner_with_no_history_starts_at_the_top_of_the_catalog(policy):
    choice = policy.choose(totals={}, band=MasteryBand.UNSEEN)
    assert choice.approach == APPROACH_CATALOG[0].code
    assert "Nothing has been tried on you yet" in choice.rationale


def test_one_bad_answer_moves_it_to_another_approach(policy):
    choice = policy.choose(
        totals={TeachingApproach.DEFINITION.value: (1, 0.1)}, band=MasteryBand.UNSEEN
    )
    assert choice.approach != TeachingApproach.DEFINITION.value
    assert "no evidence on you yet" in choice.rationale


def test_an_approach_that_works_is_kept(policy):
    choice = policy.choose(
        totals={TeachingApproach.WORKED_EXAMPLE.value: (3, 2.7)},
        band=MasteryBand.DEVELOPING,
    )
    assert choice.approach == TeachingApproach.WORKED_EXAMPLE.value
    assert "best record on you so far" in choice.rationale
    assert "0.90" in choice.rationale


def test_a_middling_approach_is_not_rewarded_with_repetition(policy):
    """At the prior, an untried approach ties and wins on fewer attempts."""
    choice = policy.choose(
        totals={TeachingApproach.DEFINITION.value: (1, 0.5)}, band=MasteryBand.UNSEEN
    )
    assert choice.approach != TeachingApproach.DEFINITION.value


def test_an_approach_that_keeps_failing_is_dropped(policy):
    choice = policy.choose(
        totals={
            TeachingApproach.DEFINITION.value: (2, 0.1),
            TeachingApproach.WORKED_EXAMPLE.value: (2, 0.2),
        },
        band=MasteryBand.NOVICE,
    )
    assert choice.approach not in {
        TeachingApproach.DEFINITION.value,
        TeachingApproach.WORKED_EXAMPLE.value,
    }


def test_every_approach_failing_says_so(policy):
    totals = {spec.code: (2, 0.2) for spec in APPROACH_CATALOG}
    choice = policy.choose(totals=totals, band=MasteryBand.NOVICE)
    assert "still under 0.50" in choice.rationale
    assert "least bad" in choice.rationale


def test_depth_follows_the_mastery_band(policy):
    depths = {
        band: policy.depth_for(band)
        for band in (
            MasteryBand.UNSEEN,
            MasteryBand.NOVICE,
            MasteryBand.DEVELOPING,
            MasteryBand.PROFICIENT,
            MasteryBand.MASTERED,
        )
    }
    assert depths[MasteryBand.UNSEEN] == 1
    assert depths[MasteryBand.MASTERED] == 5
    assert depths[MasteryBand.UNSEEN] < depths[MasteryBand.DEVELOPING] < depths[MasteryBand.MASTERED]


def test_smoothing_is_stated_arithmetic(policy):
    # (total + prior * weight) / (attempts + weight), prior 0.5, weight 2
    assert policy.smoothed(attempts=0, total_score=0.0) == 0.5
    assert policy.smoothed(attempts=1, total_score=0.0) == pytest.approx(0.3333, abs=1e-4)
    assert policy.smoothed(attempts=1, total_score=1.0) == pytest.approx(0.6667, abs=1e-4)
    assert policy.smoothed(attempts=4, total_score=4.0) == pytest.approx(0.8333, abs=1e-4)


def test_ties_are_deterministic(policy):
    first = policy.choose(totals={}, band=MasteryBand.UNSEEN)
    second = policy.choose(totals={}, band=MasteryBand.UNSEEN)
    assert first == second


def test_the_choice_carries_the_whole_record(policy):
    choice = policy.choose(
        totals={TeachingApproach.CODE.value: (2, 1.4)}, band=MasteryBand.PROFICIENT
    )
    assert len(choice.stats) == len(APPROACH_CATALOG)
    code_row = next(row for row in choice.stats if row.code == TeachingApproach.CODE.value)
    assert code_row.attempts == 2
    assert code_row.mean_score == 0.7


def test_phase_evidence_is_preferred_then_everything_then_nothing():
    phase = {TeachingApproach.ANALOGY.value: (1, 0.9)}
    everything = {TeachingApproach.CODE.value: (3, 2.0)}
    assert scoped_totals(phase_totals=phase, all_totals=everything) == (phase, "phase")
    assert scoped_totals(phase_totals={}, all_totals=everything) == (everything, "all")
    assert scoped_totals(phase_totals={}, all_totals={}) == ({}, "none")
