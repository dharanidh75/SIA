from __future__ import annotations

import re

import httpx

PROVIDER_ERRORS = (
    httpx.HTTPError,
    ValueError,
    KeyError,
    IndexError,
    TypeError,
    RuntimeError,
)

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"

PHASE_ORDER = {"foundational": 0, "intermediate": 1, "advanced": 2}
_PHASE_PREFIX = re.compile(
    r"^(foundational|intermediate|advanced)\s*:\s*", re.IGNORECASE
)


def _without_phase(description: str) -> str:
    """The reference answer, without the catalog's "Intermediate: " prefix."""
    return _PHASE_PREFIX.sub("", description or "").strip()


def _words(text: str) -> list[str]:
    """Split into tokens that keep their trailing whitespace, so joining is lossless."""
    return re.findall(r"\S+\s*", text)


def messages(prompt):
    from .prompts import SYSTEM

    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]


class GroqAdapter:
    def __init__(self, api_key: str, model: str, *, timeout: float = 25.0):
        if not api_key:
            raise ValueError("Groq requires an API key")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    def structured(self, prompt, schema, temperature):

        with httpx.Client(timeout=self.timeout) as client:
            response = client.post(
                GROQ_URL,
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={
                    "model": self.model,
                    "messages": messages(prompt),
                    "temperature": temperature,
                    "response_format": {"type": "json_object"},
                    "max_completion_tokens": 4096,
                },
            )
            response.raise_for_status()
            choice = response.json()["choices"][0]
            if not isinstance(choice, dict) or choice.get("finish_reason") != "stop":
                raise ValueError("Incomplete structured response")
            return schema.model_validate_json(choice["message"]["content"])

    def fallback(self):
        import logging

        from .prompts import PROMPT_VERSION

        logging.getLogger(__name__).warning(
            "scripted_fallback adapter=%s prompt=%s",
            type(self).__name__,
            PROMPT_VERSION,
        )
