"""The review scheduler: interval growth, collapse on failure, and the cap."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from sia.models.entities import ReviewCard
from sia.models.value_objects import Outcome
from sia.services.scheduling import MasteryIntervalScheduler


@pytest.fixture
def scheduler() -> MasteryIntervalScheduler:
    return MasteryIntervalScheduler()


def test_interval_grows_with_mastery(scheduler):
    weak = scheduler.next_interval(mastery=0.0, outcome=Outcome.CORRECT)
    middling = scheduler.next_interval(mastery=0.5, outcome=Outcome.CORRECT)
    strong = scheduler.next_interval(mastery=0.9, outcome=Outcome.CORRECT)
    assert weak == 1.0
    assert middling == 4.0
    assert strong > middling


def test_wrong_answer_collapses_to_one_day(scheduler):
    assert scheduler.next_interval(mastery=0.95, outcome=Outcome.INCORRECT) == 1.0


def test_partial_halves_the_interval(scheduler):
    full = scheduler.next_interval(mastery=0.75, outcome=Outcome.CORRECT)
    half = scheduler.next_interval(mastery=0.75, outcome=Outcome.PARTIAL)
    assert half == pytest.approx(full / 2)


def test_interval_is_capped():
    scheduler = MasteryIntervalScheduler(max_days=10.0)
    assert scheduler.next_interval(mastery=1.0, outcome=Outcome.CORRECT) == 10.0


def test_scheduler_rejects_bad_configuration():
    with pytest.raises(ValueError):
        MasteryIntervalScheduler(base_days=0)
    with pytest.raises(ValueError):
        MasteryIntervalScheduler(base_days=5, max_days=1)
    with pytest.raises(ValueError):
        MasteryIntervalScheduler().next_interval(mastery=1.5, outcome=Outcome.CORRECT)


def test_card_tracks_streak_and_lapses(scheduler):
    at = datetime(2026, 12, 26, 9, 0, 0)
    card = ReviewCard(learner_id="L", concept_id="C", due_at=at, interval_days=1.0)

    card.reschedule(outcome=Outcome.CORRECT, at=at, mastery=0.5, scheduler=scheduler)
    assert card.streak == 1
    assert card.interval_days == 4.0
    assert card.due_at == at + timedelta(days=4.0)

    card.reschedule(outcome=Outcome.INCORRECT, at=at, mastery=0.4, scheduler=scheduler)
    assert card.streak == 0
    assert card.lapses == 1
    assert card.interval_days == 1.0
    assert card.due_at == at + timedelta(days=1.0)


def test_card_due_check(scheduler):
    now = datetime(2026, 12, 26, 9, 0, 0)
    card = ReviewCard(learner_id="L", concept_id="C", due_at=now, interval_days=1.0)
    assert card.is_due(now)
    assert not card.is_due(now - timedelta(seconds=1))
