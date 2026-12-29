"""Validate access tokens against the configured project, never a client URL."""

import logging
from threading import Lock
from time import monotonic
from uuid import UUID

import httpx
from fastapi import HTTPException, Request


class RequestBudget:
    """Bound the number of hosted calls per account per worker."""

    def __init__(self):
        self.lock = Lock()
        self.calls = {}
        self.until = monotonic() + 60

    def check(self, subject):
        with self.lock:
            if monotonic() >= self.until:
                self.calls.clear()
                self.until = monotonic() + 60
            if self.calls.get(subject, 0) >= 120 or (
                subject not in self.calls and len(self.calls) >= 10000
            ):
                raise HTTPException(429, "Try again later")
            self.calls[subject] = self.calls.get(subject, 0) + 1


def authenticate(request: Request):
    cfg = request.app.state.settings
    if cfg.auth_mode == "local":
        if (
            request.client is None
            or request.client.host
            not in ("127.0.0.1", "::1", "testclient", "localhost")
            or request.url.hostname
            not in ("127.0.0.1", "::1", "testserver", "localhost")
        ):
            raise HTTPException(403, "Local mode only")
        return
    header = request.headers.get("authorization", "")
    if (
        not header.startswith("Bearer ")
        or len(header) > 8192
        or not header.isascii()
        or not header.isprintable()
    ):
        raise HTTPException(401, "Sign in required")
    try:
        response = httpx.get(
            cfg.supabase_url + "/auth/v1/user",
            headers={"Authorization": header, "apikey": cfg.publishable_key},
            timeout=5,
            follow_redirects=False,
        )
        if response.status_code in (400, 401, 403):
            raise HTTPException(401, "Sign in required")
        response.raise_for_status()
        user = response.json()
        if (
            not isinstance(user, dict)
            or user.get("role") != "authenticated"
            or user.get("is_anonymous", False) is not False
        ):
            raise HTTPException(403, "Account required")
        request.state.subject = str(UUID(str(user["id"])))
        request.app.state.budget.check(request.state.subject)
    except (httpx.HTTPError, ValueError, KeyError):
        logging.getLogger(__name__).warning("identity_provider_unavailable")
        raise HTTPException(503, "Account verification unavailable") from None
