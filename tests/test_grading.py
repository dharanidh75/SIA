"""Grading: the model's grade moves mastery, and the buttons are the override."""

from __future__ import annotations

import sqlite3

import pytest

from sia.config import sqlite_path
from sia.models.entities import Concept
from sia.models.value_objects import (
    GRADE_CORRECT,
    GRADE_PARTIAL,
    Outcome,
    outcome_for_grade,
)
from sia.services.llm import ScriptedGrader

CONCEPT = Concept(
    id="c1",
    slug="data-structures",
    name="Data structures",
    description="Foundational: lists, dictionaries, sets, and the cost of each operation.",
)


@pytest.fixture
def grader() -> ScriptedGrader:
    return ScriptedGrader()


def test_grade_thresholds_are_stated_numbers():
    assert outcome_for_grade(1.0) is Outcome.CORRECT
    assert outcome_for_grade(GRADE_CORRECT) is Outcome.CORRECT
    assert outcome_for_grade(GRADE_CORRECT - 0.01) is Outcome.PARTIAL
    assert outcome_for_grade(GRADE_PARTIAL) is Outcome.PARTIAL
    assert outcome_for_grade(GRADE_PARTIAL - 0.01) is Outcome.INCORRECT
    assert outcome_for_grade(0.0) is Outcome.INCORRECT
    with pytest.raises(ValueError):
        outcome_for_grade(1.5)


def test_a_full_answer_scores_correct(grader):
    grade = grader.grade(
        concept=CONCEPT,
        question="What is the average lookup cost of a dict?",
        expected="O(1) average, constant time",
        answer="constant time on average, O(1)",
    )
    assert grade.score >= GRADE_CORRECT
    assert grade.outcome is Outcome.CORRECT
    assert grade.graded_by == "scripted"


def test_an_empty_answer_scores_zero_and_says_so(grader):
    grade = grader.grade(
        concept=CONCEPT, question="q", expected="O(1) average", answer="   "
    )
    assert grade.score == 0.0
    assert grade.outcome is Outcome.INCORRECT
    assert "empty" in grade.feedback


def test_a_partial_answer_is_partial_and_names_what_is_missing(grader):
    grade = grader.grade(
        concept=CONCEPT,
        question="q",
        expected="lists mutable tuples immutable hashable",
        answer="lists are mutable",
    )
    assert 0.0 < grade.score < GRADE_CORRECT
    assert "Still missing:" in grade.feedback


def test_an_answer_that_restates_nothing_scores_low(grader):
    grade = grader.grade(
        concept=CONCEPT, question="q", expected="O(1) average", answer="i dont know"
    )
    assert grade.score < GRADE_PARTIAL
    assert grade.outcome is Outcome.INCORRECT


# -- through the API -------------------------------------------------------


def _first_item(client, session_id: str) -> dict:
    return client.get(f"/roadmap/{session_id}").json()["practice_item"]


@pytest.fixture
def session(client) -> dict:
    response = client.post("/session/init", json={"user_name": "grader-test"})
    assert response.status_code == 200, response.text
    body = response.json()
    client.post(
        "/chat/stream",
        json={
            "user_input": "I want to build and explain a Python backend for interviews",
            "session_id": body["session_id"],
        },
    )
    return body


def test_a_written_answer_is_graded_and_moves_mastery(client, session):
    item = _first_item(client, session["session_id"])
    response = client.post(
        "/attempt",
        json={
            "session_id": session["session_id"],
            "practice_item_id": item["id"],
            "response": "GET and POST are methods, 404 is a status code, headers carry metadata, and each request carries its own state",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["graded_by"] == "scripted"
    assert 0.0 <= body["grade"] <= 1.0
    assert body["outcome"] in {"correct", "partial", "incorrect"}
    assert body["mastery"] > 0
    assert body["feedback"]
    assert "Graded" in body["message"]


def test_a_bad_answer_does_not_raise_mastery(client, session):
    item = _first_item(client, session["session_id"])
    body = client.post(
        "/attempt",
        json={
            "session_id": session["session_id"],
            "practice_item_id": item["id"],
            "response": "no idea",
        },
    ).json()
    assert body["grade"] == 0.0
    assert body["outcome"] == "incorrect"
    assert body["mastery"] == 0.0


def test_an_outcome_overrides_the_grader(client, session):
    item = _first_item(client, session["session_id"])
    body = client.post(
        "/attempt",
        json={
            "session_id": session["session_id"],
            "practice_item_id": item["id"],
            "response": "something the grader would score badly",
            "outcome": "correct",
        },
    ).json()
    assert body["graded_by"] == "self"
    assert body["outcome"] == "correct"
    assert body["grade"] == 1.0
    assert "Recorded as correct" in body["message"]


def test_an_answer_with_neither_text_nor_outcome_is_rejected(client, session):
    item = _first_item(client, session["session_id"])
    response = client.post(
        "/attempt",
        json={
            "session_id": session["session_id"],
            "practice_item_id": item["id"],
            "response": "   ",
        },
    )
    assert response.status_code == 422


def test_the_grade_is_stored_on_the_attempt(client, session, settings):
    item = _first_item(client, session["session_id"])
    client.post(
        "/attempt",
        json={
            "session_id": session["session_id"],
            "practice_item_id": item["id"],
            "response": "methods, status codes, headers, stateless",
        },
    )
    connection = sqlite3.connect(sqlite_path(settings.database_url))
    try:
        row = connection.execute(
            "SELECT grade, graded_by, feedback FROM attempts ORDER BY attempted_at DESC LIMIT 1"
        ).fetchone()
    finally:
        connection.close()
    assert row is not None
    assert 0.0 <= row[0] <= 1.0
    assert row[1] == "scripted"
    assert row[2]


def test_the_api_grades_free_text_too(client, learner, active_goal):
    decision = client.get(f"/api/learners/{learner['id']}/next").json()
    body = client.post(
        f"/api/learners/{learner['id']}/attempts",
        json={
            "practice_item_id": decision["item"]["id"],
            "response": "methods and status codes and headers",
        },
    ).json()
    assert body["graded_by"] == "scripted"
    assert body["grade"] is not None
    assert body["outcome"] in {"correct", "partial", "incorrect"}
