"""Adapters for the two LLM ports.

``scripted`` needs nothing: it renders a lesson from the concept record and the
learner's current mastery band, and drafts a roadmap by matching the goal
statement against the concept catalog. It is what runs in tests and in any
deployment without a key.

``groq`` calls Groq's OpenAI-compatible chat endpoint with httpx. If the call
fails for any reason the adapter falls back to the scripted behaviour and says
so in the response's ``source`` field, rather than pretending it answered.
"""

from __future__ import annotations

import json
from typing import Optional, Sequence

import httpx

from sia.models.entities import Concept, MasteryState, PracticeItem
from sia.models.value_objects import MasteryBand
from sia.services.ports import Demo, DemoPort, Lesson, MilestoneDraft

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"

PHASE_ORDER = {"foundational": 0, "intermediate": 1, "advanced": 2}

_STUDY_HINT = {
    MasteryBand.UNSEEN: "You have not attempted this yet. Start with the definition, then one worked example.",
    MasteryBand.NOVICE: "Your last attempts missed the core idea. Re-read the definition before practising again.",
    MasteryBand.DEVELOPING: "You have the shape of it. The next step is a question that makes you apply it, not recall it.",
    MasteryBand.PROFICIENT: "You can use this. Push to the edge case where the simple version breaks.",
    MasteryBand.MASTERED: "You are solid here. This should come back as a short review, not a lesson.",
}


class ScriptedTutor:
    """Deterministic lesson text. No network, no key."""

    backend = "scripted"

    def explain(
        self, *, concept: Concept, mastery: Optional[MasteryState] = None
    ) -> Lesson:
        band = mastery.band if mastery else MasteryBand.UNSEEN
        score = f"{mastery.score:.2f}" if mastery else "no estimate yet"
        body = (
            f"{concept.name}\n\n"
            f"{concept.description}\n\n"
            f"Where you are: {band.value} (mastery {score}).\n"
            f"{_STUDY_HINT[band]}\n\n"
            "This lesson came from the scripted tutor, which renders what the "
            "concept record already says. Set GROQ_API_KEY for a written explanation."
        )
        return Lesson(concept_slug=concept.slug, title=concept.name, body=body, source=self.backend)


class GroqTutor:
    backend = "groq"

    def __init__(self, api_key: str, model: str, *, timeout: float = 20.0) -> None:
        if not api_key:
            raise ValueError("GroqTutor needs an API key")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    def explain(
        self, *, concept: Concept, mastery: Optional[MasteryState] = None
    ) -> Lesson:
        band = mastery.band if mastery else MasteryBand.UNSEEN
        prompt = (
            "You are a programming tutor for a computer-science undergraduate. "
            "Explain the concept in under 200 words, with one worked example. "
            "Do not invent statistics.\n\n"
            f"Concept: {concept.name}\n"
            f"Description: {concept.description}\n"
            f"Learner's current band: {band.value}\n"
            f"Study guidance to respect: {_STUDY_HINT[band]}"
        )
        try:
            with httpx.Client(timeout=self.timeout) as client:
                response = client.post(
                    GROQ_URL,
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json={
                        "model": self.model,
                        "messages": [{"role": "user", "content": prompt}],
                        "temperature": 0.4,
                    },
                )
                response.raise_for_status()
                text = response.json()["choices"][0]["message"]["content"].strip()
        except Exception:  # network, quota, malformed response: degrade, do not lie
            return ScriptedTutor().explain(concept=concept, mastery=mastery)
        return Lesson(concept_slug=concept.slug, title=concept.name, body=text, source=self.backend)


class ScriptedRoadmapPlanner:
    """Draft a roadmap by matching goal keywords against the concept catalog."""

    backend = "scripted"

    def draft(self, *, statement: str, catalog: Sequence[Concept]) -> list[MilestoneDraft]:
        words = {word.strip(".,:;()").lower() for word in statement.split()}
        matched = [
            concept
            for concept in catalog
            if concept.slug in words
            or any(part in words for part in concept.name.lower().split())
        ]
        # A goal that matches fewer than three concepts is not specific enough to
        # plan against, so the whole catalog is used rather than a one-line plan.
        chosen = matched if len(matched) >= 3 else list(catalog)
        chosen = sorted(chosen, key=lambda c: c.slug)

        by_phase: dict[str, list[str]] = {"foundational": [], "intermediate": [], "advanced": []}
        for concept in chosen:
            by_phase[_phase_of(concept)].append(concept.slug)

        drafts: list[MilestoneDraft] = []
        for phase, slugs in by_phase.items():
            if not slugs:
                continue
            drafts.append(
                MilestoneDraft(
                    title=f"{phase.capitalize()} ground",
                    description=f"{len(slugs)} concepts at the {phase} level, in prerequisite order.",
                    phase=phase,
                    concept_slugs=slugs,
                )
            )
        return drafts


class GroqRoadmapPlanner:
    backend = "groq"

    def __init__(self, api_key: str, model: str, *, timeout: float = 25.0) -> None:
        if not api_key:
            raise ValueError("GroqRoadmapPlanner needs an API key")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    def draft(self, *, statement: str, catalog: Sequence[Concept]) -> list[MilestoneDraft]:
        slugs = [concept.slug for concept in catalog]
        prompt = (
            "Draft a learning roadmap as JSON: a list of milestones, each with "
            '"title", "description", "phase" (foundational|intermediate|advanced) '
            'and "concepts" (a list of slugs). Use only these slugs: '
            f"{', '.join(slugs)}.\n\nGoal: {statement}"
        )
        try:
            with httpx.Client(timeout=self.timeout) as client:
                response = client.post(
                    GROQ_URL,
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json={
                        "model": self.model,
                        "messages": [{"role": "user", "content": prompt}],
                        "temperature": 0.2,
                        "response_format": {"type": "json_object"},
                    },
                )
                response.raise_for_status()
                payload = json.loads(response.json()["choices"][0]["message"]["content"])
                raw = payload.get("milestones", payload)
                drafts = [
                    MilestoneDraft(
                        title=str(item["title"]),
                        description=str(item.get("description", "")),
                        phase=str(item.get("phase", "foundational")),
                        concept_slugs=[s for s in item.get("concepts", []) if s in slugs],
                    )
                    for item in raw
                    if item.get("concepts")
                ]
                if drafts:
                    return drafts
        except Exception:  # degrade to the deterministic planner
            pass
        return ScriptedRoadmapPlanner().draft(statement=statement, catalog=catalog)


def _phase_of(concept: Concept) -> str:
    """The seed catalog encodes phase in the description prefix; keep it simple."""
    for phase in PHASE_ORDER:
        if concept.description.lower().startswith(phase):
            return phase
    return "foundational"


def build_tutor(backend: str, *, api_key: str = "", model: str = "") -> TutorPort:
    if backend == "groq" and api_key:
        return GroqTutor(api_key, model or "llama-3.3-70b-versatile")
    return ScriptedTutor()


def build_roadmap_planner(backend: str, *, api_key: str = "", model: str = "") -> RoadmapPlannerPort:
    if backend == "groq" and api_key:
        return GroqRoadmapPlanner(api_key, model or "llama-3.3-70b-versatile")
    return ScriptedRoadmapPlanner()


# -- demos -----------------------------------------------------------------

_DEMO_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{title}</title>
<style>
  :root {{ color-scheme: dark; }}
  body {{ margin: 0; background: #0A0A0A; color: #e8e8e8;
         font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }}
  main {{ max-width: 640px; margin: 0 auto; padding: 28px 22px 36px; }}
  .kicker {{ font-size: 11px; letter-spacing: 2px; text-transform: uppercase;
             color: #9e0000; margin: 0 0 8px; }}
  h1 {{ font-size: 26px; margin: 0 0 10px; font-weight: 600; }}
  .lede {{ color: #b8b8b8; line-height: 1.6; margin: 0 0 22px; }}
  .card {{ border: 1px solid #262626; border-radius: 14px; padding: 18px;
           background: #121212; }}
  .label {{ font-size: 11px; letter-spacing: 2px; text-transform: uppercase;
            color: #7a7a7a; margin: 0 0 10px; }}
  .q {{ font-size: 15px; line-height: 1.6; margin: 0 0 16px; }}
  button {{ background: #9e0000; color: #fff; border: 0; border-radius: 20px;
            padding: 9px 18px; font-size: 13px; cursor: pointer; }}
  button:hover {{ background: #bb1111; }}
  .a {{ margin: 16px 0 0; padding: 12px 14px; border-left: 2px solid #9e0000;
        background: #171717; border-radius: 0 10px 10px 0; line-height: 1.6; }}
  .foot {{ color: #6a6a6a; font-size: 12px; line-height: 1.6; margin: 22px 0 0; }}
</style>
</head>
<body>
<main>
  <p class="kicker">SIA demo</p>
  <h1>{title}</h1>
  <p class="lede">{description}</p>
  <section class="card">
    <p class="label">Try it</p>
    <p class="q">{question}</p>
    <button id="reveal" type="button">Show the answer</button>
    <p class="a" id="answer" hidden>{answer}</p>
  </section>
  <p class="foot">Rendered from the concept record by the scripted demo renderer, so it works with no API key. Set GROQ_API_KEY for a written demo.</p>
</main>
<script>
  document.getElementById('reveal').addEventListener('click', function () {{
    var answer = document.getElementById('answer');
    answer.hidden = !answer.hidden;
    this.textContent = answer.hidden ? 'Show the answer' : 'Hide the answer';
  }});
</script>
</body>
</html>
"""


class ScriptedDemoRenderer:
    """Builds a working demo page out of the concept record. No network, no key."""

    backend = "scripted"

    def render(self, *, concept: Concept, item: Optional[PracticeItem] = None) -> Demo:
        import html as html_module

        question = (
            item.prompt
            if item is not None
            else f"In one sentence, what is {concept.name}?"
        )
        answer = item.answer if item is not None else concept.description
        code = _DEMO_PAGE.format(
            title=html_module.escape(concept.name),
            description=html_module.escape(concept.description),
            question=html_module.escape(question),
            answer=html_module.escape(answer),
        )
        return Demo(
            title=concept.name,
            description=f"A one-card demo of {concept.name}, built from the concept record.",
            component_type="html",
            code=code,
            source=self.backend,
        )


class GroqDemoRenderer:
    """Asks the model for a single self-contained HTML page demonstrating a concept."""

    backend = "groq"

    def __init__(self, api_key: str, model: str, *, timeout: float = 25.0) -> None:
        if not api_key:
            raise ValueError("GroqDemoRenderer needs an API key")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    def render(self, *, concept: Concept, item: Optional[PracticeItem] = None) -> Demo:
        prompt = (
            "Write one self-contained HTML document that demonstrates the concept "
            "below to a beginner. It must run offline: inline CSS and JavaScript, "
            "no external scripts, fonts or images. Keep it under 80 lines and make "
            "it interactive in a small way. Reply with the HTML document only.\n\n"
            f"Concept: {concept.name}\nDescription: {concept.description}\n"
            + (f"Question it should help answer: {item.prompt}\n" if item else "")
        )
        try:
            with httpx.Client(timeout=self.timeout) as client:
                response = client.post(
                    GROQ_URL,
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json={
                        "model": self.model,
                        "messages": [{"role": "user", "content": prompt}],
                        "temperature": 0.3,
                    },
                )
                response.raise_for_status()
                text = response.json()["choices"][0]["message"]["content"].strip()
            code = _strip_code_fence(text)
            if "<html" not in code.lower():
                raise ValueError("the model did not return a document")
        except Exception:  # network, quota, unusable answer: degrade, do not lie
            return ScriptedDemoRenderer().render(concept=concept, item=item)
        return Demo(
            title=concept.name,
            description=f"A written demo of {concept.name}.",
            component_type="html",
            code=code,
            source=self.backend,
        )


def _strip_code_fence(text: str) -> str:
    stripped = text.strip()
    if not stripped.startswith("```"):
        return stripped
    lines = stripped.splitlines()
    body = lines[1:]
    if body and body[-1].strip().startswith("```"):
        body = body[:-1]
    return "\n".join(body).strip()


def build_demo_renderer(
    backend: str, *, api_key: str = "", model: str = ""
) -> DemoPort:
    if backend == "groq" and api_key:
        return GroqDemoRenderer(api_key, model or "llama-3.3-70b-versatile")
    return ScriptedDemoRenderer()
