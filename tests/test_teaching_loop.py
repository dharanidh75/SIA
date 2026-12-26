"""The second thing SIA learns: how to teach this learner.

Mastery decides what to teach next. These tests cover the other half: every
lesson records the approach it used and how deep it went, the answer to the
question written for it scores that choice, and the next lesson picks the shape
that has worked.
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from sia.config import sqlite_path

GOAL = "I want to build and explain a Python backend for interviews"
CONCEPT = "http fundamentals"


def _chat(client, session_id: str, message: str):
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
    meta = json.loads(events[-1][len("[META]"):])
    text = "".join(events[:-1]).replace("\\n", "\n")
    return text, meta, events


def _answer(client, session_id: str, text: str) -> dict:
    item = client.get(f"/roadmap/{session_id}").json()["practice_item"]
    response = client.post(
        "/attempt",
        json={"session_id": session_id, "practice_item_id": item["id"], "response": text},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _explanations(database_url: str) -> list[tuple]:
    connection = sqlite3.connect(sqlite_path(database_url))
    try:
        return connection.execute(
            "SELECT a.code, e.depth, e.body, e.rationale "
            "FROM explanations e JOIN teaching_approaches a ON a.id = e.approach_id "
            "ORDER BY e.created_at, e.rowid"
        ).fetchall()
    finally:
        connection.close()


@pytest.fixture
def session(client) -> dict:
    response = client.post("/session/init", json={"user_name": "policy-test"})
    assert response.status_code == 200, response.text
    body = response.json()
    _chat(client, body["session_id"], GOAL)
    return body


def test_a_lesson_records_the_approach_and_the_depth(client, session, settings):
    rows = _explanations(settings.database_url)
    assert len(rows) == 1
    code, depth, body, rationale = rows[0]
    assert code == "definition", "a learner with no history starts at the top of the catalog"
    assert depth == 1, "unseen concepts are taught at depth 1"
    assert body.strip(), "the explanation that was shown is stored"
    assert rationale


def test_the_question_belongs_to_the_explanation_that_produced_it(client, session, settings):
    connection = sqlite3.connect(sqlite_path(settings.database_url))
    try:
        linked = connection.execute(
            "SELECT count(*) FROM practice_items i "
            "JOIN explanations e ON e.id = i.explanation_id"
        ).fetchone()[0]
        unlinked = connection.execute(
            "SELECT count(*) FROM practice_items WHERE explanation_id IS NULL"
        ).fetchone()[0]
    finally:
        connection.close()
    assert linked == 1
    assert unlinked == 0


def test_the_answer_scores_the_approach_not_only_the_concept(client, session):
    body = _answer(client, session["session_id"], "no idea at all")
    assert body["approach"] == "definition"
    assert body["approach_name"] == "Definition"

    policy = client.get(f"/api/learners/{session['user_id']}/teaching").json()
    definition = next(row for row in policy["approaches"] if row["code"] == "definition")
    assert definition["attempts"] == 1
    assert definition["mean_score"] == body["grade"]


def test_a_weak_grade_switches_the_approach_next_time(client, session):
    _answer(client, session["session_id"], "no idea at all")
    _text, meta, _events = _chat(client, session["session_id"], f"explain {CONCEPT}")
    assert meta["practice_item"]["approach"] != "definition"
    assert "no evidence on you yet" in meta["practice_item"]["rationale"]


def test_an_approach_that_works_is_kept(client, session):
    _answer(client, session["session_id"], "no idea at all")
    _chat(client, session["session_id"], f"explain {CONCEPT}")
    good = _answer(
        client,
        session["session_id"],
        "GET and POST are methods, 404 is a status code, headers carry metadata, and it is stateless",
    )
    assert good["grade"] >= 0.75
    _text, meta, _events = _chat(client, session["session_id"], f"explain {CONCEPT}")
    assert meta["practice_item"]["approach"] == good["approach"]
    assert "best record on you" in meta["practice_item"]["rationale"]


def test_the_stream_arrives_in_pieces_and_is_stored_whole(client, session, settings):
    text, meta, events = _chat(client, session["session_id"], f"explain {CONCEPT}")
    pieces = events[:-1]
    assert len(pieces) > 20, "a lesson should arrive as many small events, not one lump"
    assert max(len(piece) for piece in pieces) < 200
    assert events[-1].startswith("[META]")
    assert "Check:" in text
    assert meta["practice_item"]["prompt"] in text

    code, _depth, body, _rationale = _explanations(settings.database_url)[-1]
    assert body in text, "the stored explanation is exactly what was streamed"
    assert len(body) > 200


def test_asking_for_the_next_item_writes_a_question_without_a_lesson(
    client, learner, active_goal, settings
):
    decision = client.get(f"/api/learners/{learner['id']}/next").json()
    assert decision["item"]["prompt"]
    assert decision["approach"], "the choice is recorded even without a lesson"
    connection = sqlite3.connect(sqlite_path(settings.database_url))
    try:
        body = connection.execute(
            "SELECT body, rationale FROM explanations ORDER BY created_at DESC LIMIT 1"
        ).fetchone()
    finally:
        connection.close()
    assert body[0] == ""
    assert "no lesson" in body[1]


def test_the_policy_endpoint_explains_itself(client, session):
    policy = client.get(
        f"/api/learners/{session['user_id']}/teaching", params={"concept_slug": "http-fundamentals"}
    ).json()
    assert policy["chosen"]["approach"]
    assert policy["chosen"]["rationale"]
    assert policy["chosen"]["depth"] >= 1
    assert len(policy["approaches"]) == 6
    assert {row["code"] for row in policy["approaches"]} >= {
        "definition",
        "worked_example",
        "analogy",
        "code",
        "counter_example",
        "socratic",
    }


def test_the_roadmap_sidebar_carries_the_teaching_policy(client, session):
    payload = client.get(f"/roadmap/{session['session_id']}").json()
    assert payload["teaching"]["chosen"]["approach"]
    assert payload["teaching"]["approaches"]


def test_the_lesson_endpoint_teaches_in_the_chosen_shape(client, learner):
    body = client.get(
        f"/api/concepts/python-core/lesson", params={"learner_id": learner["id"]}
    ).json()
    assert body["approach"]
    assert body["approach_name"]
    assert body["depth"] >= 1
    assert body["body"]
