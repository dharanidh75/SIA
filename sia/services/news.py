"""Headlines for the concepts a learner is currently on.

The news tab is the one part of the app that needs the outside world. It is a
port for that reason: ``NoNews`` keeps the whole system offline and testable,
and ``HackerNewsDigest`` reads Hacker News' public search API, caches the answer
for a few minutes and degrades to an empty digest (with a reason) rather than
inventing headlines when the network is not there.
"""

from __future__ import annotations

import time
from typing import Sequence
from urllib.parse import urlparse

import httpx

from sia.models.entities import Concept
from sia.services.ports import NewsArticle, NewsDigest, NewsPort

HN_SEARCH_URL = "https://hn.algolia.com/api/v1/search"


class NoNews:
    """The offline adapter: says news is off, never makes a headline up."""

    backend = "none"

    def digest(self, *, concepts: Sequence[Concept]) -> NewsDigest:
        return NewsDigest(
            headline=None,
            articles=[],
            source=self.backend,
            message="News is off in this deployment (SIA_NEWS_BACKEND=none).",
        )


class HackerNewsDigest:
    """Top Hacker News stories matching the concept names, cached per concept set."""

    backend = "hacker-news"

    def __init__(
        self, *, per_concept: int = 3, timeout: float = 5.0, ttl_seconds: float = 600.0
    ) -> None:
        self.per_concept = per_concept
        self.timeout = timeout
        self.ttl_seconds = ttl_seconds
        self._cache: dict[tuple[str, ...], tuple[float, NewsDigest]] = {}

    def digest(self, *, concepts: Sequence[Concept]) -> NewsDigest:
        chosen = list(concepts)[:3]
        if not chosen:
            return NewsDigest(
                headline=None,
                articles=[],
                source=self.backend,
                message="No concepts to look headlines up for yet. Build a roadmap first.",
            )

        key = tuple(concept.slug for concept in chosen)
        cached = self._cache.get(key)
        if cached and (time.monotonic() - cached[0]) < self.ttl_seconds:
            return cached[1]

        articles: list[NewsArticle] = []
        try:
            with httpx.Client(timeout=self.timeout) as client:
                for concept in chosen:
                    response = client.get(
                        HN_SEARCH_URL,
                        params={
                            "query": concept.name,
                            "tags": "story",
                            "hitsPerPage": self.per_concept,
                        },
                    )
                    response.raise_for_status()
                    for hit in response.json().get("hits", []):
                        article = _article(concept, hit)
                        if article is not None:
                            articles.append(article)
        except Exception:  # offline, rate limited, malformed: say so, do not invent
            return NewsDigest(
                headline=None,
                articles=[],
                source=self.backend,
                message="Could not reach Hacker News. The learning loop does not need it.",
            )

        digest = NewsDigest(
            headline=articles[0].title if articles else None,
            articles=articles,
            source=self.backend,
            message="" if articles else "Hacker News had nothing matching these concepts.",
        )
        self._cache[key] = (time.monotonic(), digest)
        return digest


def _article(concept: Concept, hit: dict) -> NewsArticle | None:
    title = (hit.get("title") or "").strip()
    if not title:
        return None
    object_id = hit.get("objectID")
    url = hit.get("url") or (
        f"https://news.ycombinator.com/item?id={object_id}" if object_id else ""
    )
    points = hit.get("points") or 0
    comments = hit.get("num_comments") or 0
    domain = urlparse(url).netloc.replace("www.", "") or "news.ycombinator.com"
    return NewsArticle(
        tag=concept.name,
        title=title,
        summary=f"{points} points, {comments} comments on Hacker News",
        source=domain,
        url=url,
    )


def build_news(backend: str, *, timeout: float = 5.0) -> NewsPort:
    if backend == "hacker-news":
        return HackerNewsDigest(timeout=timeout)
    return NoNews()
