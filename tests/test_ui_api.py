"""The browser app's endpoints: the session, the SSE stream, and the loop behind it."""

from __future__ import annotations

import json

import pytest

GOAL = "I want to build and explain a Python backend for interviews"


def _chat(client, session_id: str, message: str) -> tuple[str, dict]:
    """Read an SSE reply into (text, meta)."""
    response = client.post(
        "/chat/stream", json={"user_input": message, "session_id": session_id}
    )
    assert response.status_code == 200, response.text
    events = [
        line[len("data: "):]
        for line in response.text.split("\n\n")
        if line.startswith("data: ")
    ]
    assert events, "the stream carried nothing"
    meta = next(event for event in events if event.startswith("[META]"))
    text = "".join(event for event in events if not event.startswith("[META]"))
    return text.replace("\\n", "\n"), json.loads(meta[len("[META]"):])


@pytest.fixture
def session(client) -> dict:
    response = client.post("/session/init", json={"user_name": "app-learner"})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def active_session(client, session) -> dict:
    _chat(client, session["session_id"], GOAL)
    return session


def _answer(client, session_id: str, outcome: str = "correct") -> dict:
    item = client.get(f"/roadmap/{session_id}").json()["practice_item"]
    response = client.post(
        "/attempt",
        json={
            "session_id": session_id,
            "practice_item_id": item["id"],
            "outcome": outcome,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_a_new_session_has_no_roadmap(session):
    assert session["roadmap_status"] == "none"
    assert session["practice_item"] is None
    assert session["current_day"] == 1


def test_a_goal_in_chat_builds_and_confirms_a_roadmap(client, session):
    text, meta = _chat(client, session["session_id"], GOAL)
    assert "Roadmap v1" in text
    assert meta["roadmap_status"] == "active"
    assert meta["practice_item"]["id"]
    roadmap = client.get(f"/roadmap/{session['session_id']}").json()
    assert roadmap["status"] == "active"
    assert roadmap["milestones"]
    assert roadmap["milestones"][0]["concepts"]
    assert roadmap["milestones"][0]["phase"] in {"Foundational", "Intermediate", "Advanced"}


def test_a_greeting_does_not_create_a_roadmap(client, session):
    text, meta = _chat(client, session["session_id"], "hi")
    assert meta["roadmap_status"] == "none"
    assert "Tell me what you want" in text
    assert client.get(f"/roadmap/{session['session_id']}").json()["roadmap_id"] is None


def test_an_answer_moves_mastery_and_serves_the_next_item(client, active_session):
    body = _answer(client, active_session["session_id"])
    assert body["success"] is True
    assert 0 < body["mastery"] <= 1
    assert body["band"] in {"novice", "developing", "proficient", "mastered"}
    assert body["interval_days"] >= 1
    assert body["practice_item"] is not None
    assert "next review in" in body["message"]

    milestones = client.get(f"/roadmap/{active_session['session_id']}").json()["milestones"]
    scores = [concept["mastery"] for milestone in milestones for concept in milestone["concepts"]]
    assert any(score > 0 for score in scores)


def test_the_same_session_resumes_where_it_left_off(client, active_session):
    again = client.post(
        "/session/init",
        json={"user_name": "app-learner", "session_id": active_session["session_id"]},
    ).json()
    assert again["session_id"] == active_session["session_id"]
    assert again["roadmap_status"] == "active"
    assert again["practice_item"] is not None
    assert again["active_node_title"]


def test_day_complete_and_advance_refuse_while_concepts_are_below_threshold(client, active_session):
    day = client.post("/day/complete", json={"session_id": active_session["session_id"]}).json()
    assert day["success"] is True
    assert day["day_completed"] is False
    assert "below" in day["message"]

    advance = client.post("/roadmap/advance", json={"session_id": active_session["session_id"]}).json()
    assert advance["success"] is False
    assert advance["remaining"]


def test_the_milestone_completes_when_the_concepts_are_mastered(client, active_session):
    session_id = active_session["session_id"]
    for _ in range(200):
        day = client.post("/day/complete", json={"session_id": session_id}).json()
        if day["day_completed"]:
            break
        _answer(client, session_id)
    else:  # pragma: no cover - the loop above should finish long before this
        raise AssertionError("the milestone never completed")

    advance = client.post("/roadmap/advance", json={"session_id": session_id}).json()
    assert advance["success"] is True
    assert "complete" in advance["message"]

    roadmap = client.get(f"/roadmap/{session_id}").json()
    assert roadmap["milestones"][0]["completed"] is True
    # the finished milestone keeps the focus until the next one is started
    assert roadmap["milestones"][0]["is_active"] is True
    assert roadmap["day_completed"] is True


def test_progress_in_chat_reports_the_loop(client, active_session):
    _answer(client, active_session["session_id"])
    text, meta = _chat(client, active_session["session_id"], "how am I doing")
    assert "concepts mastered" in text
    assert meta["roadmap_status"] == "active"


def test_the_demo_is_a_runnable_page(client, active_session):
    demo = client.get(f"/demo/{active_session['session_id']}").json()["generated_code"]
    assert demo["component_type"] == "html"
    assert "<html" in demo["code"].lower()
    assert demo["title"]
    generated = client.post(
        "/demo/generate",
        json={"session_id": active_session["session_id"], "concept": "normalization"},
    ).json()
    assert generated["generated_code"]["title"] == "Database normalisation"


def test_news_is_offline_by_default_and_says_so(client, active_session):
    news = client.get(f"/news/{active_session['session_id']}").json()
    assert news["articles"] == []
    assert news["headline"] is None
    assert "off" in news["message"]


def test_unknown_sessions_are_404s(client):
    assert client.get("/roadmap/nope").status_code == 404
    assert client.post("/day/complete", json={"session_id": "nope"}).status_code == 404
    assert (
        client.post(
            "/attempt",
            json={"session_id": "nope", "practice_item_id": "x", "outcome": "correct"},
        ).status_code
        == 404
    )


def test_an_answer_needs_a_real_outcome(client, active_session):
    item = client.get(f"/roadmap/{active_session['session_id']}").json()["practice_item"]
    response = client.post(
        "/attempt",
        json={
            "session_id": active_session["session_id"],
            "practice_item_id": item["id"],
            "outcome": "sort of",
        },
    )
    assert response.status_code == 422
