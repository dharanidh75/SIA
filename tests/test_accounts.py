import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from sia.config import Settings
from sia.controllers.app import create_app
from sia.db.transfer import transfer
from sia.models.accounts import Accounts
from sia.models.orm import ReceiptRow


def hosted(url):
    return Settings(
        database_url=url,
        auth_mode="supabase",
        supabase_url="https://example.invalid",
        publishable_key="sb_publishable_synthetic",
    )


@pytest.fixture
def identity(monkeypatch):
    def verify(url, headers, **kwargs):
        assert url == "https://example.invalid/auth/v1/user"
        token = headers["Authorization"].split()[-1]
        if token == "offline":
            raise httpx.TimeoutException("offline")
        return httpx.Response(
            401 if token == "expired" else 200,
            request=httpx.Request("GET", url),
            json={
                "id": token,
                "role": "authenticated",
                "is_anonymous": token == "anonymous",
            },
        )

    monkeypatch.setattr("sia.controllers.access.httpx.get", verify)


def auth(token=None):
    return {"Authorization": "Bearer " + (token or str(uuid4()))}


def test_authentication(tmp_path, identity):
    client = TestClient(create_app(hosted(f"sqlite:///{tmp_path}/auth.db")))
    for token, status in [
        (None, 401),
        ("expired", 401),
        ("anonymous", 403),
        ("offline", 503),
        ("invalid", 503),
    ]:
        assert (
            client.post(
                "/session/init", json={}, headers=auth(token) if token else {}
            ).status_code
            == status
        )
    with pytest.raises(ValueError):
        create_app(Settings(database_url="postgresql://localhost/example"))


@pytest.mark.parametrize("postgres", [False, True])
def test_account_boundaries_and_atomic_answers(
    tmp_path, postgres, identity, monkeypatch
):
    url = f"sqlite:///{tmp_path}/legacy.db"
    legacy = TestClient(create_app(Settings(database_url=url)))
    old = legacy.post("/session/init", json={"user_name": "existing"}).json()
    if postgres:
        target = os.getenv("SIA_TEST_PG_URL")
        if not target:
            pytest.skip("Requires disposable empty PostgreSQL database")
        transfer(url, target)
        with pytest.raises(ValueError, match="empty"):
            transfer(url, target)
        url = target
    app = create_app(hosted(url))
    a, b = auth(), auth()
    with TestClient(app) as client:

        def init(_):
            return client.post(
                "/session/init", headers=a, json={"user_name": "existing"}
            ).json()

        with ThreadPoolExecutor(2) as pool:
            first, second = pool.map(init, range(2))
        user = first["user_id"]
        sid = first["session_id"]
        assert user == second["user_id"] != old["user_id"]
        assert (
            client.post(
                "/session/init", headers=b, json={"user_name": "existing"}
            ).json()["user_id"]
            != user
        )
        assert (
            client.get(
                "/session/" + old["session_id"] + "/state", headers=a
            ).status_code
            == 404
        )
        path = "/api/learners/" + user
        goal = client.post(
            path + "/goals",
            headers=a,
            json={"statement": "Learn Python backend development"},
        ).json()
        roadmap = "/api/roadmaps/" + goal["roadmap"]["id"]
        for endpoint in (
            path,
            path + "/progress",
            roadmap,
            "/session/" + sid + "/state",
            "/api/sessions/" + sid + "/turns",
            "/api/concepts/test/lesson?learner_id=" + user,
        ):
            assert client.get(endpoint, headers=b).status_code == 404
        for endpoint in (
            roadmap + "/confirm",
            "/session/init",
            "/chat/stream",
            "/day/complete",
            "/demo/generate",
        ):
            assert (
                client.post(
                    endpoint,
                    headers=b,
                    json={
                        "session_id": sid,
                        "user_input": "hello",
                        "concept": "python",
                    },
                ).status_code
                == 404
            )
        assert client.post(roadmap + "/confirm", headers=a).status_code == 200
        item = client.get(path + "/next", headers=a).json()["item"]["id"]
        payload = {"practice_item_id": item, "outcome": "correct"}

        def submit(_):
            return client.post(
                path + "/attempts",
                headers={**a, "Idempotency-Key": "one"},
                json=payload,
            )

        with ThreadPoolExecutor(2) as pool:
            x, y = pool.map(submit, range(2))
        assert x.status_code == y.status_code == 201 and x.json() == y.json()
        payload["outcome"] = "partial"
        assert submit(0).status_code == 409
        assert client.get(path, headers=a).json()["attempts"] == 1
        headers = {**a, "Idempotency-Key": "two"}

        def fail(*args):
            raise RuntimeError("forced rollback")

        with monkeypatch.context() as patch:
            patch.setattr(Accounts, "record", fail)
            with pytest.raises(RuntimeError, match="forced rollback"):
                client.post(
                    "/attempt", headers=headers, json={**payload, "session_id": sid}
                )
        assert client.get(path, headers=a).json()["attempts"] == 1
        for _ in range(2):
            assert (
                client.post(
                    "/attempt", headers=headers, json={**payload, "session_id": sid}
                ).status_code
                == 200
            )
        assert client.get(path, headers=a).json()["attempts"] == 2
        with app.state.session_factory() as s:
            assert s.scalar(select(func.count()).select_from(ReceiptRow)) == 2

        def distinct(key):
            return client.post(
                path + "/attempts", headers={**a, "Idempotency-Key": key}, json=payload
            )

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(distinct, ["three", "four"]))
        assert all(r.status_code == 201 for r in results)
        assert client.get(path, headers=a).json()["attempts"] == 4
        from sia.models.orm import MasteryStateRow

        with app.state.session_factory() as s:
            assert (
                s.scalar(
                    select(MasteryStateRow.evidence_count).where(
                        MasteryStateRow.learner_id == user
                    )
                )
                == 4
            )


def test_budget_is_scoped():
    from fastapi import HTTPException

    from sia.controllers.access import RequestBudget

    budget = RequestBudget()
    for _ in range(120):
        budget.check("one")
    with pytest.raises(HTTPException) as error:
        budget.check("one")
    assert error.value.status_code == 429
    budget.check("two")


def test_pre_account_snapshot(tmp_path):
    import sqlite3

    from sia.db.migrate import _legacy, apply_migrations

    path = tmp_path / "before.db"
    url = f"sqlite:///{path}"
    _legacy(url)
    with sqlite3.connect(path) as db:
        db.execute(
            "INSERT INTO learners(id,handle,created_at) VALUES ('old','legacy',CURRENT_TIMESTAMP)"
        )
    apply_migrations(url)
    apply_migrations(url)
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT handle FROM learners WHERE id='old'").fetchone() == (
            "legacy",
        )
        assert db.execute("SELECT count(*) FROM accounts").fetchone() == (0,)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_explicit_learner_is_linked(tmp_path, identity):
    app = create_app(hosted(f"sqlite:///{tmp_path}/direct.db"))
    with TestClient(app) as client:
        a = auth()
        response = client.post("/api/learners", headers=a, json={"handle": "private"})
        assert response.status_code == 201
        assert (
            client.post(
                "/api/learners", headers=a, json={"handle": "other"}
            ).status_code
            == 409
        )
        assert (
            client.post("/session/init", headers=a, json={}).json()["user_id"]
            == response.json()["id"]
        )
        assert client.get("/health", headers=a).status_code == 200
