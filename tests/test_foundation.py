"""M1 application and adapter boundary tests, using synthetic learner data."""

import ast
import json
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from pydantic import ValidationError
from sqlalchemy import event

from sia.config import Settings, sqlite_path
from sia.models.entities import Concept
from sia.services.llm import GroqDemoRenderer, GroqGrader, GroqRoadmapPlanner, GroqTutor
from sia.services.ports import ExplanationStream
from sia.services.provider_outputs import GradeOutput, QuestionOutput

TOPIC = Concept(
    id="synthetic", slug="alpha", name="Alpha", description="An example concept"
)
GOAL = "I want to build and explain a Python backend for interviews"


def turn(client, sid, text):
    response = client.post("/chat/stream", json={"session_id": sid, "user_input": text})
    assert response.status_code == 200
    return json.loads(response.text.split("data: [META]")[-1])


def start(client):
    session = client.post("/session/init", json={}).json()
    turn(client, session["session_id"], GOAL)
    return session


def test_isolated_practice(client):
    a, b = start(client), start(client)
    assert a["user_id"] != b["user_id"]

    def item(session):
        return client.get("/roadmap/" + session["session_id"]).json()["practice_item"]

    foreign = item(a)
    assert foreign["id"] != item(b)["id"]
    body = {"practice_item_id": foreign["id"], "outcome": "correct"}
    assert (
        client.post("/attempt", json=dict(body, session_id=b["session_id"])).status_code
        == 404
    )
    assert (
        client.post(
            "/api/learners/" + b["user_id"] + "/attempts", json=body
        ).status_code
        == 404
    )
    assert item(b)["mastery"] == 0


def test_render_once(client, app):
    sid = start(client)["session_id"]
    renderer = app.state.services.companion.conversation.demo
    with patch.object(renderer, "render", wraps=renderer.render) as render:
        meta = turn(client, sid, "show me a demo")
        render.assert_called_once()
    assert meta["generated_code"] is True
    demo = meta["demo"]
    assert demo["card"]["type"] == "study-card.v1"
    assert demo["source"] == "scripted"
    assert "<script" not in demo["code"]
    assert "<details>" in demo["code"]


def test_stream_failure_rolls_back(client, app):
    sid = start(client)["session_id"]

    def broken():
        yield "partial"
        raise RuntimeError("private detail")

    before = client.get("/health").json()
    with patch.object(
        app.state.services.tutor,
        "stream_explain",
        return_value=ExplanationStream(tokens=broken(), source="groq"),
    ):
        meta = turn(client, sid, "teach me the next concept")
    assert "error" in meta and "private" not in str(meta)
    assert client.get("/health").json() == before
    with app.state.session_factory() as session:
        from sia.models.repositories import Repositories

        assert all(
            t.content != "teach me the next concept"
            for t in Repositories(session).study_sessions.turns(sid)
        )


def test_health_count_is_one_query(app, client):
    with app.state.session_factory() as session:
        engine = session.get_bind()
    calls = []

    def count(_conn, _cursor, statement, *args):
        if "FROM practice_items" in statement:
            calls.append(statement)

    event.listen(engine, "before_cursor_execute", count)
    try:
        assert client.get("/health").json()["database"] == "sqlite"
        assert len(calls) == 1 and "count(" in calls[0].lower()
    finally:
        event.remove(engine, "before_cursor_execute", count)


def test_secrets_and_validation_input_redacted(client):
    secret = "fixture-private-value"
    assert secret not in repr(Settings(groq_api_key=secret, database_url=secret))
    with pytest.raises(ValueError) as error:
        sqlite_path(secret)
    assert secret not in str(error.value)
    response = client.post("/attempt", json={"response": secret})
    assert response.status_code == 422 and secret not in response.text


@pytest.mark.parametrize("score", [True, "1", -1, 1.2, float("nan")])
def test_invalid_grades(score):
    with pytest.raises(ValidationError):
        GradeOutput(score=score, feedback="sample")
    with pytest.raises(ValidationError):
        QuestionOutput(question=" ", reference_answer="x", difficulty=1)


def completion(payload):
    response = Mock()
    response.json.return_value = {
        "choices": [
            {"message": {"content": json.dumps(payload)}, "finish_reason": "stop"}
        ]
    }
    return response


def test_validated_provider_contracts():
    with patch("httpx.Client") as client:
        post = client.return_value.__enter__.return_value.post
        post.side_effect = [
            completion(
                {"question": "Why?", "reference_answer": "Because", "difficulty": 2}
            ),
            completion({"score": 0.83, "feedback": "Good"}),
            completion(
                {
                    "milestones": [
                        {
                            "title": "Plan",
                            "description": "Basics",
                            "phase": "foundational",
                            "concepts": ["alpha"],
                        }
                    ]
                }
            ),
            completion(
                {
                    "example": "<script>alert(1)</script>",
                    "question": "Which?",
                    "answer": "Alpha",
                }
            ),
            completion({"score": "bad", "feedback": "wrong"}),
        ]
        args = ("fake", "fixture")
        assert GroqTutor(*args).check_question(concept=TOPIC).source == "groq"
        grade = dict(concept=TOPIC, question="Why?", expected="Alpha", answer="Alpha")
        assert GroqGrader(*args).grade(**grade).score == 0.83
        assert (
            GroqRoadmapPlanner(*args).draft(statement="Study", catalog=[TOPIC])[0].title
            == "Plan"
        )
        demo = GroqDemoRenderer(*args).render(concept=TOPIC)
        assert (
            demo.source == "groq"
            and "&lt;script&gt;" in demo.code
            and "<script" not in demo.code
        )
        assert GroqGrader(*args).grade(**grade).graded_by == "scripted"


def test_truncated_provider_stream():
    with patch("httpx.Client") as client:
        response = client.return_value.stream.return_value.__enter__.return_value
        response.iter_lines.return_value = [
            'data: {"choices":[{"delta":{"content":"half"}}]}'
        ]
        stream = GroqTutor("fixture", "demo").stream_explain(concept=TOPIC)
        with pytest.raises(ValueError, match="terminator"):
            list(stream.tokens)
        client.return_value.close.assert_called_once()


def test_dependency_direction():
    root = Path(__file__).resolve().parents[1] / "sia"
    for layer, banned in {
        "services": ("fastapi", "sqlalchemy", "sia.controllers", "sia.views"),
        "models": ("fastapi", "sia.controllers", "sia.views", "sia.services"),
    }.items():
        for path in (root / layer).glob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf8"))):
                names = (
                    [a.name for a in node.names]
                    if isinstance(node, ast.Import)
                    else [node.module or ""]
                    if isinstance(node, ast.ImportFrom)
                    else []
                )
                assert not any(name.startswith(banned) for name in names), path
