"""Shared stand-ins for the fallback dashboard tests: reply builders and a recording fake API."""

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from streamlit.testing.v1 import AppTest

from frontend.fallback import client

APP_PATH = Path(__file__).resolve().parent.parent / "app.py"
# A reserved name that never resolves, so no test can reach a server another process runs.
UNREACHABLE_BASE = "http://sf-api.invalid:9"
# Only catches a hang; a normal app run takes well under a second.
APP_RUN_TIMEOUT_S = 60

Handler = Callable[[httpx.Request], httpx.Response]

LOCAL_NOT_CONFIGURED = "Local mode is not configured on this machine."
# The API's thread_id rule (docs/contracts.md, ask-request), for a sent id that is not empty.
THREAD_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

MOCK_TITLE = "SovereignFin-3M mock API"
LIVE_TITLE = "SovereignFin-3M API"
HEALTH_OK = {"status": "ok", "components": {"llm": "up", "qdrant": "up", "postgres": "up"}}


def citation(**overrides: Any) -> dict[str, Any]:
    """One Citation as the server sends it."""
    base = {
        "id": "rag:1",
        "source": "rag",
        "ticker": "AAPL",
        "text": "Total net sales were $383.3 billion in 2023.",
    }
    return {**base, **overrides}


def chart(chart_type: str = "bar", **overrides: Any) -> dict[str, Any]:
    """One ChartSpec as the server sends it."""
    base = {
        "chart_type": chart_type,
        "title": "Late payments by vendor",
        "x_field": "vendor_name",
        "y_fields": ["late_count"],
        "data": [
            {"vendor_name": "Acme Supply", "late_count": 3},
            {"vendor_name": "Globex Parts", "late_count": 1},
        ],
    }
    return {**base, **overrides}


def rows(count: int) -> list[dict[str, Any]]:
    """`count` chart data rows with the default chart's fields."""
    return [{"vendor_name": f"v{i}", "late_count": i} for i in range(count)]


def ask_reply(**overrides: Any) -> dict[str, Any]:
    """One AskResponse as the server sends it; answered with one citation by default."""
    base = {
        "answer": "Apple's total net sales were $383.3 billion in 2023 [1].",
        "outcome": "answered",
        "citations": [citation()],
        "chart": None,
        "route": ["rag"],
        "latency_ms": 1234,
        "mode": "cloud",
        "warnings": [],
    }
    return {**base, **overrides}


def respond(status: int = 200, body: Any = None, **kwargs: Any) -> Handler:
    """A handler that answers every request with this status and JSON body."""
    return lambda _request: httpx.Response(status, json=body, **kwargs)


def raising(error: Exception) -> Handler:
    """A handler that raises this error, as the transport would."""

    def handler(_request: httpx.Request) -> httpx.Response:
        raise error

    return handler


class FakeApi:
    """Answers /ask, /health and /openapi.json from replaceable handlers; records every request."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.ask: Handler = respond(body=ask_reply())
        self.health: Handler = respond(body=HEALTH_OK)
        self.openapi: Handler = respond(body={"info": {"title": LIVE_TITLE}})

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if request.method == "POST" and path.endswith("/ask"):
            return self.ask(request)
        if request.method == "GET" and path.endswith("/health"):
            return self.health(request)
        if request.method == "GET" and path.endswith("/openapi.json"):
            return self.openapi(request)
        raise AssertionError(f"unexpected request {request.method} {request.url}")

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handle))

    def ask_bodies(self) -> list[dict[str, Any]]:
        return [json.loads(r.content) for r in self.requests if r.url.path == "/ask"]

    def health_calls(self) -> int:
        return sum(1 for r in self.requests if r.url.path == "/health")

    def openapi_calls(self) -> int:
        return sum(1 for r in self.requests if r.url.path == "/openapi.json")


@pytest.fixture
def fake_api(monkeypatch: pytest.MonkeyPatch) -> FakeApi:
    """A FakeApi the app and client.make_client() use; the real API base is unreachable."""
    fake = FakeApi()
    monkeypatch.setenv("SF_API_BASE", UNREACHABLE_BASE)
    monkeypatch.setenv("SF_LLM_PROVIDER", "stub")
    monkeypatch.setattr(client, "make_client", fake.client)
    return fake


@pytest.fixture
def app(fake_api: FakeApi) -> AppTest:
    """The dashboard, not yet run; every HTTP call goes to fake_api."""
    return AppTest.from_file(str(APP_PATH), default_timeout=APP_RUN_TIMEOUT_S)


def ask(at: AppTest, question: str) -> AppTest:
    """Type a question into the box and press Ask; returns the app after the rerun."""
    at.text_area(key="question").input(question)
    at.button(key="ask").click()
    return at.run()
