"""Thin client for the SpeechForge API, used by the Streamlit interface."""

from __future__ import annotations

import os

import httpx

API = os.environ.get("API_URL", "http://127.0.0.1:8000").rstrip("/") + "/api"


class ApiError(Exception):
    pass


class Client:
    def __init__(self, token: str | None = None):
        self.token = token

    def call(self, method: str, path: str, **kw):
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        try:
            r = httpx.request(method, API + path, headers=headers, timeout=kw.pop("timeout", 60), **kw)
        except httpx.HTTPError as exc:
            raise ApiError("The SpeechForge server cannot be reached. Is it running?") from exc
        if r.status_code >= 400:
            try:
                detail = r.json()["detail"]
            except Exception:
                detail = f"The server answered with an error ({r.status_code})."
            raise ApiError(detail)
        return r

    def json(self, method: str, path: str, **kw):
        r = self.call(method, path, **kw)
        return r.json() if r.content else None
