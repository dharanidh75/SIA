"""The API end to end, through the HTTP surface a client actually uses."""

from __future__ import annotations


def test_health_reports_the_scripted_tutor(client):
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["tutor"] == "scripted"
    assert body["grader"] == "scripted"
    assert body["roadmap_planner"] == "scripted"
    assert body["concepts"] == 9
    # No question bank: every question is written on demand for one learner.
    assert body["practice_items"] == 0
    assert body["approaches"] == 6
    assert body["explanations"] == 0


def test_create_learner_then_read_it_back(client, learner):
    assert learner["handle"] == "dharanidharan"
    fetched = client.get(f"/api/learners/{learner['id']}").json()
    assert fetched["id"] == learner["id"]
    assert fetched["goals"] == 0
    assert fetched["attempts"] == 0


def test_duplicate_handle_is_a_conflict(client, learner):
    response = client.post("/api/learners", json={"handle": learner["handle"]})
    assert response.status_code == 409


def test_unknown_learner_is_a_404(client):
    assert client.get("/api/learners/nope").status_code == 404


def test_goal_creates_a_draft_roadmap(client, learner):
    response = client.post(
        f"/api/learners/{learner['id']}/goals",
        json={"statement": "I want to be able to build and explain a Python backend"},
    )
    assert response.status_code == 201, response.text
    goal = response.json()
    assert goal["status"] == "draft"
    roadmap = goal["roadmap"]
    assert roadmap["status"] == "draft"
    assert roadmap["version"] == 1
    assert len(roadmap["milestones"]) >= 1
    assert roadmap["concept_count"] >= 1
    assert all(concept["band"] == "unseen" for milestone in roadmap["milestones"] for concept in milestone["concepts"])


def test_next_item_needs_a_confirmed_roadmap(client, learner):
    client.post(
        f"/api/learners/{learner['id']}/goals",
        json={"statement": "learn python"},
    )
    response = client.get(f"/api/learners/{learner['id']}/next")
    assert response.status_code == 409
    assert "goal" in response.json()["detail"]


def test_next_item_explains_itself(client, learner, active_goal):
    response = client.get(f"/api/learners/{learner['id']}/next")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["reason"] in {"due_review", "frontier", "maintenance"}
    assert body["item"]["prompt"]
    assert "chosen because" in body["explanation"]
    assert body["mastery"] == 0.0


def test_attempt_updates_mastery_and_returns_the_next_item(client, learner, active_goal):
    decision = client.get(f"/api/learners/{learner['id']}/next").json()
    response = client.post(
        f"/api/learners/{learner['id']}/attempts",
        json={
            "practice_item_id": decision["item"]["id"],
            "outcome": "correct",
            "response": "lists are mutable",
            "latency_ms": 4200,
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["outcome"] == "correct"
    assert body["mastery"] == 0.4
    assert body["band"] == "developing"
    assert body["interval_days"] >= 1.0
    assert body["next"] is not None


def test_attempt_rejects_an_unknown_item(client, learner, active_goal):
    response = client.post(
        f"/api/learners/{learner['id']}/attempts",
        json={"practice_item_id": "nope", "outcome": "correct"},
    )
    assert response.status_code == 404


def test_attempt_rejects_an_invalid_outcome(client, learner, active_goal):
    decision = client.get(f"/api/learners/{learner['id']}/next").json()
    response = client.post(
        f"/api/learners/{learner['id']}/attempts",
        json={"practice_item_id": decision["item"]["id"], "outcome": "maybe"},
    )
    assert response.status_code == 422


def test_progress_reports_mastery_due_and_next(client, learner, active_goal):
    decision = client.get(f"/api/learners/{learner['id']}/next").json()
    client.post(
        f"/api/learners/{learner['id']}/attempts",
        json={"practice_item_id": decision["item"]["id"], "outcome": "incorrect"},
    )
    body = client.get(f"/api/learners/{learner['id']}/progress").json()
    assert body["learner_id"] == learner["id"]
    assert len(body["concepts"]) == active_goal["concept_count"]

    # A wrong answer schedules the card for tomorrow, so nothing is due yet:
    # the concept comes back as the next frontier item instead.
    assert body["due_count"] == 0
    assert body["weakest"]
    assert body["next"]["reason"] == "frontier"
    answered = next(c for c in body["concepts"] if c["id"] == decision["concept"]["id"])
    assert answered["evidence_count"] == 1
    assert answered["band"] == "novice"


def test_study_session_and_turns_are_persisted(client, learner):
    session = client.post(f"/api/learners/{learner['id']}/sessions").json()
    client.post(
        f"/api/sessions/{session['id']}/turns",
        json={"role": "learner", "content": "what is a foreign key?"},
    )
    client.post(
        f"/api/sessions/{session['id']}/turns",
        json={"role": "tutor", "content": "a value that must exist in the parent table"},
    )
    turns = client.get(f"/api/sessions/{session['id']}/turns").json()
    assert [turn["role"] for turn in turns] == ["learner", "tutor"]


def test_turn_rejects_an_unknown_session(client):
    response = client.post(
        "/api/sessions/nope/turns", json={"role": "learner", "content": "hello"}
    )
    assert response.status_code == 404


def test_lesson_comes_from_the_scripted_tutor(client):
    body = client.get("/api/concepts/python-core/lesson").json()
    assert body["source"] == "scripted"
    assert "Python core" in body["title"]
    assert body["body"]


def test_lesson_404_for_an_unknown_concept(client):
    assert client.get("/api/concepts/nope/lesson").status_code == 404
