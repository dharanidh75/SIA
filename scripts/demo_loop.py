"""Walk the learning loop and print what the system decided and why.

    python scripts/demo_loop.py

Runs against a throwaway database, so it never touches your real data.
"""

from __future__ import annotations

import tempfile

from fastapi.testclient import TestClient

from sia.config import Settings
from sia.controllers.app import create_app


def main() -> None:
    workdir = tempfile.mkdtemp()
    app = create_app(
        Settings(database_url=f"sqlite:///{workdir}/demo.db", tutor_backend="scripted"),
        seed_curriculum=True,
    )
    client = TestClient(app)

    learner = client.post("/api/learners", json={"handle": "demo"}).json()
    goal = client.post(
        f"/api/learners/{learner['id']}/goals",
        json={"statement": "I want to build and explain a Python backend for interviews"},
    ).json()
    client.post(f"/api/roadmaps/{goal['roadmap']['id']}/confirm")
    print(f"learner {learner['id']}")
    print(f"roadmap v{goal['roadmap']['version']}: {goal['roadmap']['concept_count']} concepts "
          f"in {len(goal['roadmap']['milestones'])} milestones\n")

    for step in range(1, 11):
        decision = client.get(f"/api/learners/{learner['id']}/next").json()
        print(f"[{step:02d}] {decision['explanation']}")
        print(f"     Q (difficulty {decision['item']['difficulty']}): {decision['item']['prompt']}")
        result = client.post(
            f"/api/learners/{learner['id']}/attempts",
            json={"practice_item_id": decision["item"]["id"], "outcome": "correct"},
        ).json()
        print(f"     -> mastery {result['mastery']:.3f} ({result['band']}), "
              f"next review in {result['interval_days']:.1f} days\n")

    progress = client.get(f"/api/learners/{learner['id']}/progress").json()
    print(f"mastered: {progress['mastered_count']} / {len(progress['concepts'])}  "
          f"due now: {progress['due_count']}")
    print("weakest:", ", ".join(concept["slug"] for concept in progress["weakest"]))


if __name__ == "__main__":
    main()
