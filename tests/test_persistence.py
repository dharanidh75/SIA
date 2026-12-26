"""State lives in the database, not in the process.

Two application instances with no shared memory, pointed at the same file, must
agree on what to serve next. v1 kept that state in a module-level dict.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from sia.config import Settings
from sia.controllers.app import create_app


def test_a_fresh_process_sees_the_same_next_item(settings):
    first_app = create_app(settings, seed_curriculum=True)
    with TestClient(first_app) as first:
        learner = first.post("/api/learners", json={"handle": "restart-test"}).json()
        goal = first.post(
            f"/api/learners/{learner['id']}/goals",
            json={"statement": "learn python"},
        ).json()
        first.post(f"/api/roadmaps/{goal['roadmap']['id']}/confirm")

        decision = first.get(f"/api/learners/{learner['id']}/next").json()
        first.post(
            f"/api/learners/{learner['id']}/attempts",
            json={"practice_item_id": decision["item"]["id"], "outcome": "correct"},
        )
        before = first.get(f"/api/learners/{learner['id']}/next").json()
        progress_before = first.get(f"/api/learners/{learner['id']}/progress").json()

    # A second app on the same database file: no in-memory state carries over.
    second_app = create_app(
        Settings(database_url=settings.database_url, tutor_backend="scripted"),
        seed_curriculum=False,
    )
    with TestClient(second_app) as second:
        after = second.get(f"/api/learners/{learner['id']}/next").json()
        progress_after = second.get(f"/api/learners/{learner['id']}/progress").json()

    assert after["item"]["id"] == before["item"]["id"]
    assert after["reason"] == before["reason"]
    assert progress_after["concepts"] == progress_before["concepts"]
    assert progress_after["due_count"] == progress_before["due_count"]


def test_seeding_twice_does_not_duplicate_the_curriculum(settings):
    app = create_app(settings, seed_curriculum=True)
    with TestClient(app) as client:
        first = client.get("/health").json()
    app_again = create_app(settings, seed_curriculum=True)
    with TestClient(app_again) as client:
        second = client.get("/health").json()

    assert first["concepts"] == second["concepts"] == 9
    assert first["approaches"] == second["approaches"] == 6
    assert first["practice_items"] == second["practice_items"] == 0
