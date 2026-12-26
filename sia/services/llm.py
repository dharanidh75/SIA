"""Adapters for the model-shaped jobs.

``scripted`` needs nothing: it renders the concept record in the shape of the
chosen teaching approach, writes the check question for that approach, and
grades an answer by how much of the reference answer it actually covers. It is
what runs in tests and in any deployment without a key, and it is what a model
adapter falls back to rather than inventing an answer when a call fails.

``groq`` speaks Groq's OpenAI-compatible API with httpx. Explanations stream
token by token; the check question and the grade are single JSON calls.

Nothing in this module is vendor-specific above the adapter class. A different
provider means one more adapter and one more branch in the ``build_*``
functions, not a change anywhere else in the system.
"""

from __future__ import annotations

import json
import re
from typing import Iterator, Optional, Sequence

import httpx

from sia.models.entities import Concept, MasteryState, PracticeItem
from sia.models.value_objects import (
    MasteryBand,
    Outcome,
    TeachingApproach,
    outcome_for_grade,
)
from sia.services.ports import (
    CheckQuestion,
    Demo,
    DemoPort,
    ExplanationStream,
    Grade,
    GraderPort,
    Lesson,
    MilestoneDraft,
    RoadmapPlannerPort,
    TutorPort,
)
from sia.services.teaching import BY_CODE, DEPTH_TEXT, phase_of

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"

# Groq's catalogue changes; this is what the account had when the adapter was
# last run against the live API. `GROQ_MODEL` overrides it, and a model that has
# been retired degrades to the scripted adapter rather than breaking the app.
DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"

PHASE_ORDER = {"foundational": 0, "intermediate": 1, "advanced": 2}

_STUDY_HINT = {
    MasteryBand.UNSEEN: "You have not attempted this yet. Start with the definition, then one worked example.",
    MasteryBand.NOVICE: "Your last attempts missed the core idea. Re-read the definition before practising again.",
    MasteryBand.DEVELOPING: "You have the shape of it. The next step is a question that makes you apply it, not recall it.",
    MasteryBand.PROFICIENT: "You can use this. Push to the edge case where the simple version breaks.",
    MasteryBand.MASTERED: "You are solid here. This should come back as a short review, not a lesson.",
}


_PHASE_PREFIX = re.compile(r"^(foundational|intermediate|advanced)\s*:\s*", re.IGNORECASE)


def _without_phase(description: str) -> str:
    """The reference answer, without the catalog's "Intermediate: " prefix."""
    return _PHASE_PREFIX.sub("", description or "").strip()


def _words(text: str) -> list[str]:
    """Split into tokens that keep their trailing whitespace, so joining is lossless."""
    return re.findall(r"\S+\s*", text)


# -- the scripted tutor -----------------------------------------------------

_SCRIPTED_SHAPE = {
    TeachingApproach.DEFINITION.value: (
        "Here it is in the plainest form I have.\n\n"
        "{description}\n\n"
        "Read it twice. The first clause says what it is, the second says where "
        "it applies. If you can say it back in one sentence without the words "
        '"thing" or "stuff", you have it.'
    ),
    TeachingApproach.WORKED_EXAMPLE.value: (
        "A worked example needs a case, and this tutor only has the concept "
        "record, so the case is yours to pick.\n\n"
        "{description}\n\n"
        "Do this now: name one thing you built or used this week, and point at "
        "{name} inside it. Then say what would have broken without it. That is "
        "the walk-through."
    ),
    TeachingApproach.ANALOGY.value: (
        "An analogy is a mapping, and the useful half is where it breaks.\n\n"
        "{description}\n\n"
        "Finish this: {name} is to a system what ____ is to ____. Then, "
        "immediately, say where that mapping stops being true. The second half "
        "is the part that teaches you something."
    ),
    TeachingApproach.CODE.value: (
        "Code would be five lines here, and this tutor cannot run it for you.\n\n"
        "{description}\n\n"
        "Write the smallest program that shows {name}, print one intermediate "
        "value, and predict the output before you run it. If the prediction is "
        "wrong, you have found the exact thing to study."
    ),
    TeachingApproach.COUNTER_EXAMPLE.value: (
        "Counter-examples teach the boundary, which is the part people skip.\n\n"
        "{description}\n\n"
        "Find a case where the rule looks like it applies and does not. Ask "
        "what has to be true for {name} to work at all. Whatever that is, that "
        "is the concept."
    ),
    TeachingApproach.SOCRATIC.value: (
        "Three questions, no answers. Answer them before reading on.\n\n"
        "{description}\n\n"
        "1. What does {name} solve that a simpler approach does not?\n"
        "2. What breaks first if you get it wrong?\n"
        "3. Where would you expect to see it in something you have already used?\n\n"
        "All three: you know it. Only the first: you know the definition."
    ),
}

_SCRIPTED_EDGE = (
    "\n\nAt depth {depth}: also work out the failure mode. What does {name} look "
    "like when it is half-applied, and how would you notice?"
)

_SCRIPTED_QUESTION = {
    TeachingApproach.DEFINITION.value: (
        "In one or two sentences, define {name} and say what problem it solves."
    ),
    TeachingApproach.WORKED_EXAMPLE.value: (
        "Walk through one concrete case of {name}, step by step, and say what "
        "each step does."
    ),
    TeachingApproach.ANALOGY.value: (
        "Explain {name} with an analogy, then say exactly where the analogy "
        "breaks down."
    ),
    TeachingApproach.CODE.value: (
        "Write or describe the smallest piece of code that shows {name}, and say "
        "what it prints."
    ),
    TeachingApproach.COUNTER_EXAMPLE.value: (
        "Describe a case where {name} does not apply, or where the obvious rule "
        "fails, and say why."
    ),
    TeachingApproach.SOCRATIC.value: (
        "Without repeating the definition: why does {name} exist, and what "
        "breaks without it?"
    ),
}


class ScriptedTutor:
    """Deterministic teaching text. No network, no key.

    It does not invent a worked example or a code listing, because it has none:
    it puts the concept record into the shape of the chosen approach and tells
    the learner what to do in that shape. The approach itself is real - the
    policy chose it, and the question that follows is written for it.
    """

    backend = "scripted"

    def stream_explain(
        self,
        *,
        concept: Concept,
        mastery: Optional[MasteryState] = None,
        approach: str = TeachingApproach.DEFINITION.value,
        depth: int = 1,
        learner_brief: str = "",
    ) -> ExplanationStream:
        body = self.render(concept=concept, mastery=mastery, approach=approach, depth=depth)
        return ExplanationStream(tokens=iter(_words(body)), source=self.backend)

    def render(
        self,
        *,
        concept: Concept,
        mastery: Optional[MasteryState] = None,
        approach: str = TeachingApproach.DEFINITION.value,
        depth: int = 1,
    ) -> str:
        shape = _SCRIPTED_SHAPE.get(approach, _SCRIPTED_SHAPE[TeachingApproach.DEFINITION.value])
        band = mastery.band if mastery else MasteryBand.UNSEEN
        score = f"mastery {mastery.score:.2f}" if mastery else "no estimate yet"
        parts = [
            f"{concept.name}\n\n",
            shape.format(description=concept.description, name=concept.name),
        ]
        if depth >= 4:
            parts.append(_SCRIPTED_EDGE.format(depth=depth, name=concept.name))
        parts.append(
            f"\n\nWhere you are: {band.value} ({score}). {_STUDY_HINT[band]}"
        )
        parts.append(
            "\n\nScripted tutor: this is your concept record in the shape of a "
            "lesson. With a model key it writes the lesson instead."
        )
        return "".join(parts)

    def check_question(
        self,
        *,
        concept: Concept,
        mastery: Optional[MasteryState] = None,
        approach: str = TeachingApproach.DEFINITION.value,
        depth: int = 1,
        explanation: str = "",
    ) -> CheckQuestion:
        template = _SCRIPTED_QUESTION.get(
            approach, _SCRIPTED_QUESTION[TeachingApproach.DEFINITION.value]
        )
        return CheckQuestion(
            prompt=template.format(name=concept.name),
            expected=_without_phase(concept.description),
            difficulty=max(1, min(5, depth)),
            source=self.backend,
        )

    def explain(
        self,
        *,
        concept: Concept,
        mastery: Optional[MasteryState] = None,
        approach: str = TeachingApproach.DEFINITION.value,
        depth: int = 1,
    ) -> Lesson:
        body = self.render(concept=concept, mastery=mastery, approach=approach, depth=depth)
        return Lesson(
            concept_slug=concept.slug,
            title=concept.name,
            body=body,
            source=self.backend,
            approach=approach,
            depth=depth,
        )


# -- the model tutor --------------------------------------------------------


class GroqTutor:
    backend = "groq"

    def __init__(self, api_key: str, model: str, *, timeout: float = 30.0) -> None:
        if not api_key:
            raise ValueError("GroqTutor needs an API key")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    def _explain_prompt(
        self,
        *,
        concept: Concept,
        mastery: Optional[MasteryState],
        approach: str,
        depth: int,
        learner_brief: str,
    ) -> str:
        spec = BY_CODE.get(approach)
        band = mastery.band if mastery else MasteryBand.UNSEEN
        score = f"{mastery.score:.2f}" if mastery else "no estimate yet"
        return (
            "You are a programming tutor for a computer-science undergraduate in "
            "India preparing for placement interviews. Teach the concept below "
            "using exactly one teaching shape, because this learner's record "
            "says that shape works for them.\n\n"
            f"Concept: {concept.name}\n"
            f"Curriculum note: {concept.description}\n"
            f"Teaching shape to use: {spec.name if spec else approach} - "
            f"{spec.instruction if spec else ''}\n"
            f"Depth: {depth} of 5 - {DEPTH_TEXT.get(depth, 'as deep as it goes')}.\n"
            f"Learner's band on this concept: {band.value} (mastery {score}).\n"
            f"Study guidance to respect: {_STUDY_HINT[band]}\n"
            + (f"What you know about this learner: {learner_brief}\n" if learner_brief else "")
            + "\nRules: plain prose, no markdown headings, no bullet lists, under "
            "220 words, one concrete example, do not invent statistics or "
            "citations. End with one sentence the learner can act on."
        )

    def stream_explain(
        self,
        *,
        concept: Concept,
        mastery: Optional[MasteryState] = None,
        approach: str = TeachingApproach.DEFINITION.value,
        depth: int = 1,
        learner_brief: str = "",
    ) -> ExplanationStream:
        prompt = self._explain_prompt(
            concept=concept,
            mastery=mastery,
            approach=approach,
            depth=depth,
            learner_brief=learner_brief,
        )
        try:
            client = httpx.Client(timeout=self.timeout)
            context = client.stream(
                "POST",
                GROQ_URL,
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={
                    "model": self.model,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.5,
                    "stream": True,
                },
            )
            response = context.__enter__()
            if response.status_code >= 400:
                response.read()
                context.__exit__(None, None, None)
                client.close()
                raise RuntimeError(f"groq returned {response.status_code}")
        except Exception:  # no key, network, quota: degrade, do not lie
            fallback = ScriptedTutor().stream_explain(
                concept=concept, mastery=mastery, approach=approach, depth=depth
            )
            return ExplanationStream(tokens=fallback.tokens, source=fallback.source)

        def tokens() -> Iterator[str]:
            try:
                for raw in response.iter_lines():
                    line = raw.decode() if isinstance(raw, bytes) else raw
                    if not line or not line.startswith("data: "):
                        continue
                    data = line[len("data: "):].strip()
                    if data == "[DONE]":
                        break
                    try:
                        payload = json.loads(data)
                    except ValueError:
                        continue
                    delta = (
                        payload.get("choices", [{}])[0].get("delta", {}).get("content")
                    )
                    if delta:
                        yield delta
            except Exception:  # the stream died mid-sentence; keep what arrived
                return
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
        spec = BY_CODE.get(approach)
        prompt = (
            "Write one check question about the concept below, for a learner who "
            "has just been taught it in a specific shape. The question must test "
            "the concept the way it was taught, not ask for a definition "
            "regardless.\n\n"
            f"Concept: {concept.name}\n"
            f"Curriculum note: {concept.description}\n"
            f"Taught as: {spec.name if spec else approach}\n"
            f"The lesson the learner just read:\n{explanation[:1500]}\n\n"
            'Reply with JSON only: {"question": "...", "reference_answer": "...", '
            '"difficulty": 1-5}. The question is addressed to the learner, the '
            "reference answer is what a good answer must contain, and difficulty "
            "is how hard the question is, not how hard the concept is."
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
                        "response_format": {"type": "json_object"},
                    },
                )
                response.raise_for_status()
                payload = json.loads(response.json()["choices"][0]["message"]["content"])
            question = str(payload.get("question", "")).strip()
            expected = str(payload.get("reference_answer", "")).strip()
            difficulty = int(payload.get("difficulty", depth) or depth)
            if not question or not expected:
                raise ValueError("the model returned an incomplete question")
            return CheckQuestion(
                prompt=question,
                expected=expected,
                difficulty=max(1, min(5, difficulty)),
                source=self.backend,
            )
        except Exception:  # degrade to the scripted question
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


# -- grading ----------------------------------------------------------------

_STOPWORDS = {
    "the", "and", "for", "that", "this", "with", "from", "are", "was", "were",
    "you", "your", "its", "into", "than", "then", "when", "what",
    "which", "have", "has", "had", "not", "but", "can", "will", "would",
    "should", "about", "there", "their", "they", "them", "some", "any", "all",
    "one", "two", "how", "why", "does", "did", "doing", "use", "used", "using",
}


def _content_tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9_]+", (text or "").lower())
    return {word for word in words if len(word) > 2 and word not in _STOPWORDS}


def _stem(word: str) -> str:
    """A crude stem: the first five letters. mutable/mutability meet here."""
    return word[:5] if len(word) >= 5 else word


class ScriptedGrader:
    """Grades by how much of the reference answer the answer actually covers.

    Lexical, not semantic: it rewards the ideas in the reference answer being
    present and says which ones are missing. A word counts as covered when its
    first five letters match, so "stateless" covers "statelessness". It cannot
    tell a right answer phrased in unexpected words from a wrong one, which is
    exactly the gap a model adapter closes.
    """

    backend = "scripted"

    def grade(
        self, *, concept: Concept, question: str, expected: str, answer: str
    ) -> Grade:
        answer_tokens = _content_tokens(answer)
        expected_tokens = _content_tokens(expected) or _content_tokens(concept.name)
        if not answer_tokens:
            return Grade(
                score=0.0,
                outcome=Outcome.INCORRECT,
                feedback=(
                    "Nothing to grade: the answer was empty. Say what you think "
                    "in your own words, even if you are unsure."
                ),
                graded_by=self.backend,
            )

        answer_stems = {_stem(word) for word in answer_tokens}
        covered = {word for word in expected_tokens if _stem(word) in answer_stems}
        missing = expected_tokens - covered
        ratio = len(covered) / max(1, len(expected_tokens))
        # A little credit for a substantive answer that paraphrases the
        # reference instead of reusing its words.
        score = min(1.0, round(ratio * 1.15, 3))
        if len(_content_tokens(answer)) < 3:
            score = min(score, 0.2)

        covered_text = (
            "Covered: " + ", ".join(sorted(covered)) + "."
            if covered
            else "None of the reference ideas came through."
        )
        missing_text = (
            " Still missing: " + ", ".join(sorted(missing)) + "." if missing else ""
        )
        return Grade(
            score=score,
            outcome=outcome_for_grade(score),
            feedback=covered_text + missing_text,
            graded_by=self.backend,
        )


class GroqGrader:
    """Asks the model how good the answer is, and why."""

    backend = "model"

    def __init__(self, api_key: str, model: str, *, timeout: float = 25.0) -> None:
        if not api_key:
            raise ValueError("GroqGrader needs an API key")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    def grade(
        self, *, concept: Concept, question: str, expected: str, answer: str
    ) -> Grade:
        prompt = (
            "You are grading one answer in a programming tutorial. Be strict but "
            "fair: an answer that shows the right idea in different words is "
            "correct, an answer that only restates the question is not.\n\n"
            f"Concept: {concept.name}\n"
            f"Question asked: {question}\n"
            f"What a good answer contains: {expected}\n"
            f"The learner answered: {answer}\n\n"
            'Reply with JSON only: {"score": 0.0-1.0, "feedback": "two sentences, '
            'the second saying what to fix"}. 0.75 and above means correct, 0.40 '
            "to 0.75 partial, below 0.40 incorrect."
        )
        try:
            with httpx.Client(timeout=self.timeout) as client:
                response = client.post(
                    GROQ_URL,
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json={
                        "model": self.model,
                        "messages": [{"role": "user", "content": prompt}],
                        "temperature": 0.0,
                        "response_format": {"type": "json_object"},
                    },
                )
                response.raise_for_status()
                payload = json.loads(response.json()["choices"][0]["message"]["content"])
            score = max(0.0, min(1.0, float(payload.get("score", 0.0))))
            feedback = str(payload.get("feedback", "")).strip()
            return Grade(
                score=round(score, 3),
                outcome=outcome_for_grade(score),
                feedback=feedback,
                graded_by=self.backend,
            )
        except Exception:  # degrade to the scripted grader, and say so
            return ScriptedGrader().grade(
                concept=concept, question=question, expected=expected, answer=answer
            )


# -- roadmap drafting -------------------------------------------------------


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
            by_phase[phase_of(concept)].append(concept.slug)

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


# -- builders ---------------------------------------------------------------


def build_tutor(backend: str, *, api_key: str = "", model: str = "") -> TutorPort:
    if backend == "groq" and api_key:
        return GroqTutor(api_key, model or DEFAULT_GROQ_MODEL)
    return ScriptedTutor()


def build_grader(backend: str, *, api_key: str = "", model: str = "") -> GraderPort:
    if backend == "groq" and api_key:
        return GroqGrader(api_key, model or DEFAULT_GROQ_MODEL)
    return ScriptedGrader()


def build_roadmap_planner(backend: str, *, api_key: str = "", model: str = "") -> RoadmapPlannerPort:
    if backend == "groq" and api_key:
        return GroqRoadmapPlanner(api_key, model or DEFAULT_GROQ_MODEL)
    return ScriptedRoadmapPlanner()


def build_demo_renderer(
    backend: str, *, api_key: str = "", model: str = ""
) -> DemoPort:
    if backend == "groq" and api_key:
        return GroqDemoRenderer(api_key, model or DEFAULT_GROQ_MODEL)
    return ScriptedDemoRenderer()
