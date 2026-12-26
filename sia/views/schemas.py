"""Inbound request contracts.

Validation happens here, at the edge, so the services can assume well-formed
input. Field constraints mirror the CHECK constraints in the schema: a request
that would violate the database is rejected with a 422 before it gets there.

An answer carries either free text (which the model grades) or an outcome (which
overrides the model). Both are optional here and the controller rejects a body
that has neither, because "one of these two" is not a pydantic field type.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class CreateLearnerRequest(BaseModel):
    handle: str = Field(min_length=1, max_length=120, description="Display handle, unique.")


class CreateGoalRequest(BaseModel):
    statement: str = Field(min_length=3, max_length=500, description="What the learner wants to be able to do.")


class SubmitAttemptRequest(BaseModel):
    practice_item_id: str = Field(min_length=1)
    response: str = Field(default="", max_length=4000, description="The answer, to be graded.")
    outcome: str | None = Field(
        default=None,
        pattern="^(correct|partial|incorrect)$",
        description="Manual override of the grade.",
    )
    latency_ms: int = Field(default=0, ge=0, le=86_400_000)


class StartSessionRequest(BaseModel):
    learner_id: str = Field(min_length=1)


class TurnRequest(BaseModel):
    role: str = Field(pattern="^(learner|tutor)$")
    content: str = Field(min_length=1, max_length=8000)


class ExplainRequest(BaseModel):
    concept_slug: str = Field(min_length=1)


# -- the browser app's contracts -------------------------------------------
# These mirror the shapes v1's React app already sends. They are here for the
# same reason as the rest: validation at the edge, so nothing downstream has to
# defend itself against a malformed body.


class SessionInitRequest(BaseModel):
    user_name: str = Field(default="Learner", min_length=1, max_length=120)
    session_id: str | None = Field(default=None, max_length=64)


class ChatStreamRequest(BaseModel):
    user_input: str = Field(min_length=1, max_length=2000)
    session_id: str = Field(min_length=1, max_length=64)


class UiAttemptRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)
    practice_item_id: str = Field(min_length=1, max_length=64)
    response: str = Field(default="", max_length=4000)
    outcome: str | None = Field(default=None, pattern="^(correct|partial|incorrect)$")
    latency_ms: int = Field(default=0, ge=0, le=86_400_000)


class UiDemoRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)
    concept: str | None = Field(default=None, max_length=200)


class SessionActionRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)
