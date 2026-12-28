from __future__ import annotations

import json
from typing import Iterator, Optional

import httpx

from sia.models.entities import Concept, MasteryState
from sia.models.value_objects import (
    TeachingApproach,
)
from sia.services.ports import (
    CheckQuestion,
    ExplanationStream,
    Lesson,
)

from .prompts import (
    explain_prompt,
    question_prompt,
)
from .provider_common import GROQ_URL, PROVIDER_ERRORS, GroqAdapter, messages
from .provider_outputs import QuestionOutput
from .scripted_tutor import ScriptedTutor


class GroqTutor(GroqAdapter):
    backend = "groq"

    def stream_explain(
        self,
        *,
        concept: Concept,
        mastery: Optional[MasteryState] = None,
        approach: str = TeachingApproach.DEFINITION.value,
        depth: int = 1,
        learner_brief: str = "",
    ) -> ExplanationStream:
        prompt = explain_prompt(
            concept=concept,
            mastery=mastery,
            approach=approach,
            depth=depth,
            learner_brief=learner_brief,
        )
        client = httpx.Client(timeout=self.timeout)
        try:
            context = client.stream(
                "POST",
                GROQ_URL,
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={
                    "model": self.model,
                    "messages": messages(prompt),
                    "max_completion_tokens": 2048,
                    "temperature": 0.5,
                    "stream": True,
                },
            )
            response = context.__enter__()
            if not response.is_success:
                context.__exit__(None, None, None)
                raise RuntimeError(f"groq returned {response.status_code}")
        except PROVIDER_ERRORS:
            client.close()
            self.fallback()
            fallback = ScriptedTutor().stream_explain(
                concept=concept, mastery=mastery, approach=approach, depth=depth
            )
            return ExplanationStream(tokens=fallback.tokens, source=fallback.source)

        def tokens() -> Iterator[str]:
            try:
                size = 0
                for line in response.iter_lines():
                    if not line.startswith("data: "):
                        continue
                    data = line[6:].strip()
                    if data == "[DONE]" and size:
                        return
                    choice = json.loads(data)["choices"][0]
                    if choice.get("finish_reason") not in (None, "stop"):
                        raise ValueError("Incomplete lesson")
                    delta = choice["delta"].get("content")
                    if delta:
                        size += len(delta)
                        if not isinstance(delta, str) or size > 16000:
                            raise ValueError("Invalid lesson")
                        yield delta
                raise ValueError("Missing stream terminator")
            finally:
                context.__exit__(None, None, None)
                client.close()

        return ExplanationStream(tokens=tokens(), source=self.backend)

    def check_question(
        self,
        *,
        concept: Concept,
        mastery: Optional[MasteryState] = None,
        approach: str = TeachingApproach.DEFINITION.value,
        depth: int = 1,
        explanation: str = "",
    ) -> CheckQuestion:
        prompt = question_prompt(concept, approach, explanation)
        try:
            output = self.structured(prompt, QuestionOutput, 0.4)
            return CheckQuestion(
                prompt=output.question,
                expected=output.reference_answer,
                difficulty=output.difficulty,
                source=self.backend,
            )
        except PROVIDER_ERRORS:
            self.fallback()
            return ScriptedTutor().check_question(
                concept=concept,
                mastery=mastery,
                approach=approach,
                depth=depth,
                explanation=explanation,
            )

    def explain(
        self,
        *,
        concept: Concept,
        mastery: Optional[MasteryState] = None,
        approach: str = TeachingApproach.DEFINITION.value,
        depth: int = 1,
    ) -> Lesson:
        stream = self.stream_explain(
            concept=concept, mastery=mastery, approach=approach, depth=depth
        )
        body = "".join(stream.tokens).strip()
        return Lesson(
            concept_slug=concept.slug,
            title=concept.name,
            body=body,
            source=stream.source,
            approach=approach,
            depth=depth,
        )
