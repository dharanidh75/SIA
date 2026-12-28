"""Validated contracts for non-streaming Groq responses."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Text = Annotated[
    str, StringConstraints(min_length=1, max_length=4000, strip_whitespace=True)
]


class Output(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)


class QuestionOutput(Output):
    question: Text
    reference_answer: Text
    difficulty: int = Field(ge=1, le=5)


class GradeOutput(Output):
    score: float = Field(ge=0, le=1)
    feedback: Text


class MilestoneOutput(Output):
    title: Text
    description: Text
    phase: Literal["foundational", "intermediate", "advanced"]
    concepts: list[Text] = Field(min_length=1, max_length=100)


class PlanOutput(Output):
    milestones: list[MilestoneOutput] = Field(min_length=1, max_length=50)


class DemoOutput(Output):
    example: Text
    question: Text
    answer: Text
