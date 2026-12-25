"""Shared fixtures: a throwaway database per test, and an app bound to it."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from sia.config import Settings
from sia.controllers.app import create_app


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        database_url=f"sqlite:///{tmp_path / 'sia.db'}",
        tutor_backend="scripted",
        groq_api_key="",
    )


@pytest.fixture
def app(settings):
    return create_app(settings, seed_curriculum=True)


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def learner(client) -> dict:
    response = client.post("/api/learners", json={"handle": "dharanidharan"})
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture
def active_goal(client, learner) -> dict:
    response = client.post(
        f"/api/learners/{learner['id']}/goals",
        json={"statement": "I want to be able to build and explain a Python backend for interviews"},
    )
    assert response.status_code == 201, response.text
    goal = response.json()
    confirmed = client.post(f"/api/roadmaps/{goal['roadmap']['id']}/confirm")
    assert confirmed.status_code == 200, confirmed.text
    return confirmed.json()
