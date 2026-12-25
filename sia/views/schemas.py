"""Inbound request contracts.

Validation happens here, at the edge, so the services can assume well-formed
input. Field constraints mirror the CHECK constraints in the schema: a request
that would violate the database is rejected with a 422 before it gets there.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class CreateLearnerRequest(BaseModel):
    handle: str = Field(min_length=1, max_length=120, description="Display handle, unique.")


class CreateGoalRequest(BaseModel):
    statement: str = Field(min_length=3, max_length=500, description="What the learner wants to be able to do.")


class SubmitAttemptRequest(BaseModel):
    practice_item_id: str = Field(min_length=1)
    outcome: str = Field(pattern="^(correct|partial|incorrect)$")
    response: str = Field(default="", max_length=4000)
    latency_ms: int = Field(default=0, ge=0, le=86_400_000)


class StartSessionRequest(BaseModel):
    learner_id: str = Field(min_length=1)


class TurnRequest(BaseModel):
    role: str = Field(pattern="^(learner|tutor)$")
    content: str = Field(min_length=1, max_length=8000)


class ExplainRequest(BaseModel):
    concept_slug: str = Field(min_length=1)
