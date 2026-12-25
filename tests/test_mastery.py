"""The mastery model: bounds, decay, difficulty weighting, and its guard rails."""

from __future__ import annotations

import pytest

from sia.models.entities import MasteryState
from sia.models.value_objects import MasteryBand, Outcome
from sia.services.mastery import EwmaMasteryModel


@pytest.fixture
def model() -> EwmaMasteryModel:
    return EwmaMasteryModel()


def test_first_correct_answer_moves_half(model):
    score = model.next_score(current=0.0, evidence_count=0, outcome=Outcome.CORRECT, difficulty=3)
    assert score == 0.5


def test_learning_rate_decays_with_evidence(model):
    rates = [model.learning_rate(n) for n in range(0, 12)]
    assert rates[0] == 0.5
    assert rates[3] == 0.2
    assert all(later <= earlier for earlier, later in zip(rates, rates[1:]))
    assert rates[-1] >= model.alpha_floor


def test_score_is_always_within_bounds(model):
    score = 0.0
    for _ in range(200):
        score = model.next_score(
            current=score, evidence_count=0, outcome=Outcome.CORRECT, difficulty=5
        )
    assert 0.0 <= score <= 1.0

    score = 1.0
    for _ in range(200):
        score = model.next_score(
            current=score, evidence_count=0, outcome=Outcome.INCORRECT, difficulty=1
        )
    assert 0.0 <= score <= 1.0


def test_hard_correct_answer_moves_more_than_easy_one(model):
    easy = model.next_score(current=0.2, evidence_count=2, outcome=Outcome.CORRECT, difficulty=1)
    hard = model.next_score(current=0.2, evidence_count=2, outcome=Outcome.CORRECT, difficulty=5)
    assert hard > easy


def test_missing_an_easy_item_hurts_more_than_missing_a_hard_one(model):
    easy_miss = model.next_score(
        current=0.8, evidence_count=2, outcome=Outcome.INCORRECT, difficulty=1
    )
    hard_miss = model.next_score(
        current=0.8, evidence_count=2, outcome=Outcome.INCORRECT, difficulty=5
    )
    assert easy_miss < hard_miss


def test_partial_sits_between_correct_and_incorrect(model):
    correct = model.next_score(current=0.3, evidence_count=1, outcome=Outcome.CORRECT, difficulty=3)
    partial = model.next_score(current=0.3, evidence_count=1, outcome=Outcome.PARTIAL, difficulty=3)
    wrong = model.next_score(current=0.3, evidence_count=1, outcome=Outcome.INCORRECT, difficulty=3)
    assert correct > partial > wrong


def test_model_rejects_impossible_input(model):
    with pytest.raises(ValueError):
        model.next_score(current=1.5, evidence_count=0, outcome=Outcome.CORRECT, difficulty=3)
    with pytest.raises(ValueError):
        model.next_score(current=0.5, evidence_count=0, outcome=Outcome.CORRECT, difficulty=9)
    with pytest.raises(ValueError):
        model.learning_rate(-1)


def test_mastery_state_owns_its_own_update(model):
    state = MasteryState(learner_id="L1", concept_id="C1")
    assert state.band is MasteryBand.UNSEEN
    assert not state.is_mastered(0.8)

    from datetime import datetime

    at = datetime(2026, 12, 26, 9, 0, 0)
    state.apply(outcome=Outcome.CORRECT, difficulty=3, at=at, model=model)

    assert state.evidence_count == 1
    assert state.last_attempt_at == at
    assert state.score == 0.5
    assert state.band is MasteryBand.DEVELOPING


def test_band_boundaries():
    from sia.models.value_objects import band_for

    assert band_for(0.0, 0) is MasteryBand.UNSEEN
    assert band_for(0.1, 1) is MasteryBand.NOVICE
    assert band_for(0.5, 1) is MasteryBand.DEVELOPING
    assert band_for(0.7, 1) is MasteryBand.PROFICIENT
    assert band_for(0.9, 1) is MasteryBand.MASTERED
