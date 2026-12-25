"""The loop closes: evidence changes what is served next.

This is the claim the problem statement makes, tested end to end through the API
rather than on a unit.
"""

from __future__ import annotations

MASTERY_THRESHOLD = 0.80


def _next(client, learner_id: str) -> dict:
    response = client.get(f"/api/learners/{learner_id}/next")
    assert response.status_code == 200, response.text
    return response.json()


def _answer(client, learner_id: str, item_id: str, outcome: str) -> dict:
    response = client.post(
        f"/api/learners/{learner_id}/attempts",
        json={"practice_item_id": item_id, "outcome": outcome, "latency_ms": 3000},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_correct_answers_master_a_concept_and_move_the_planner_on(client, learner, active_goal):
    learner_id = learner["id"]
    first = _next(client, learner_id)
    first_slug = first["concept"]["slug"]

    last = None
    for _ in range(12):
        decision = _next(client, learner_id)
        if decision["concept"]["slug"] != first_slug:
            break
        last = _answer(client, learner_id, decision["item"]["id"], "correct")

    assert last is not None
    assert last["mastery"] >= MASTERY_THRESHOLD, (
        f"expected mastery >= {MASTERY_THRESHOLD} on {first_slug}, got {last['mastery']}"
    )
    assert last["band"] == "mastered"

    following = _next(client, learner_id)
    assert following["concept"]["slug"] != first_slug, (
        "the planner kept serving a concept the learner had mastered"
    )


def test_review_interval_lengthens_as_mastery_grows(client, learner, active_goal):
    learner_id = learner["id"]
    first = _next(client, learner_id)
    slug = first["concept"]["slug"]

    intervals = []
    for _ in range(8):
        decision = _next(client, learner_id)
        if decision["concept"]["slug"] != slug:
            break
        result = _answer(client, learner_id, decision["item"]["id"], "correct")
        intervals.append(result["interval_days"])

    assert len(intervals) >= 2
    assert intervals[-1] > intervals[0], f"interval did not grow: {intervals}"


def test_a_wrong_answer_drops_mastery_and_brings_the_card_back_tomorrow(client, learner, active_goal):
    learner_id = learner["id"]
    decision = _next(client, learner_id)

    for _ in range(3):
        decision = _next(client, learner_id)
        built_up = _answer(client, learner_id, decision["item"]["id"], "correct")

    assert built_up["mastery"] > 0.5

    failed = _answer(client, learner_id, decision["item"]["id"], "incorrect")
    assert failed["mastery"] < built_up["mastery"]
    assert failed["interval_days"] == 1.0
    assert failed["next"] is not None


def test_the_same_inputs_produce_the_same_decision(client, learner, active_goal):
    learner_id = learner["id"]
    first = _next(client, learner_id)
    second = _next(client, learner_id)
    assert first["item"]["id"] == second["item"]["id"]
    assert first["reason"] == second["reason"]
