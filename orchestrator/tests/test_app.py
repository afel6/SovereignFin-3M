"""HTTP app: host and CORS guards, body checks, error mapping, the time cap, the success reply."""

import asyncio
import json
import logging
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

import orchestrator.app
import orchestrator.graph
from database.queries import QueryError, QueryParamsError
from orchestrator.api_contract import AskRequest, AskResponse, Citation
from orchestrator.app import create_app
from orchestrator.llm import LLMError
from rag_engine.store import RetrievalError

REPO_ROOT = Path(__file__).resolve().parents[2]
GOOD_BODY = {"question": "What were Apple's total net sales in 2023?"}
LOCAL_UNCONFIGURED = {"detail": "Local mode is not configured on this machine."}
CLOUD_UNCONFIGURED = {"detail": "Cloud mode is not configured: set NVIDIA_API_KEY."}
SUBPROCESS_LIMIT_S = 120
TRACING_NAMES = (
    "LANGSMITH_TRACING_V2",
    "LANGCHAIN_TRACING_V2",
    "LANGSMITH_TRACING",
    "LANGCHAIN_TRACING",
)


@pytest.fixture(autouse=True)
def stub_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """No ambient service settings; the stub provider is selected."""
    for name in list(os.environ):
        if name.startswith("SF_LLM_"):
            monkeypatch.delenv(name)
    for name in ("DATABASE_URL", "QDRANT_URL", "PGHOSTADDR", "PGSERVICE", "NVIDIA_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SF_LLM_PROVIDER", "stub")


class Recorder:
    """A stand-in for graph.answer that records its calls and returns or raises `outcome`."""

    def __init__(self, outcome: Any = None) -> None:
        self.calls: list[tuple[Any, AskRequest, float]] = []
        self.outcome = outcome if outcome is not None else make_response()

    def __call__(self, graphs: Any, request: AskRequest, deadline: float) -> AskResponse:
        self.calls.append((graphs, request, deadline))
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


def make_response(**fields: Any) -> AskResponse:
    base: dict[str, Any] = {
        "answer": "Net sales were $383.3 billion [1].",
        "outcome": "answered",
        "citations": [Citation(id="c1", source="rag", ticker="AAPL", text="Net sales 383,285")],
        "chart": None,
        "route": ["rag"],
        "latency_ms": 0,
        "mode": "cloud",
        "warnings": [],
    }
    return AskResponse(**{**base, **fields})


@pytest.fixture
def answer(monkeypatch: pytest.MonkeyPatch) -> Recorder:
    recorder = Recorder()
    monkeypatch.setattr(orchestrator.graph, "answer", recorder)
    return recorder


@contextmanager
def client_for(base_url: str) -> Iterator[TestClient]:
    app = create_app(checkpointer=InMemorySaver(), warm_up=False)
    with TestClient(app, base_url=base_url, raise_server_exceptions=False) as client:
        yield client


@pytest.mark.parametrize("base_url", ["http://evil.example", "http://testserver"])
def test_foreign_host_header_is_400(base_url: str, answer: Recorder) -> None:
    """Fails an app without TrustedHostMiddleware (the request would reach the route)."""
    with client_for(base_url) as client:
        reply = client.post("/ask", json=GOOD_BODY)
    assert reply.status_code == 400
    assert answer.calls == []


def test_localhost_host_header_is_accepted(answer: Recorder) -> None:
    """Fails an app whose allowed hosts omit localhost."""
    with client_for("http://localhost") as client:
        assert client.post("/ask", json=GOOD_BODY).status_code == 200


@pytest.mark.parametrize("origin", ["http://localhost:5173", "http://localhost:8501"])
def test_cors_preflight_allows_the_two_ui_origins(origin: str, app_client: TestClient) -> None:
    """Fails an app that sends no allow-origin header or a wildcard."""
    reply = app_client.options(
        "/ask", headers={"Origin": origin, "Access-Control-Request-Method": "POST"}
    )
    assert reply.headers["access-control-allow-origin"] == origin


def test_cors_preflight_denies_other_origins(app_client: TestClient) -> None:
    """Fails an app that allows every origin."""
    reply = app_client.options(
        "/ask",
        headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert "access-control-allow-origin" not in reply.headers


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"question": ""},
        {"question": "   "},
        {"question": "q" * 2001},
        {"question": "ok", "mode": "remote"},
        {"question": "ok", "thread_id": "a$b"},
        {"question": "ok", "thread_id": "t" * 65},
    ],
    ids=["missing", "empty", "blank", "2001-chars", "mode-remote", "thread-symbol", "thread-65"],
)
def test_invalid_body_is_422_and_never_reaches_the_graph(
    body: dict[str, Any], app_client: TestClient, answer: Recorder
) -> None:
    """Fails an app that checks the body after calling the graph or loosens a bound."""
    assert app_client.post("/ask", json=body).status_code == 422
    assert answer.calls == []


def test_non_json_body_is_422(app_client: TestClient, answer: Recorder) -> None:
    """Fails an app that answers 500 or 400 for a body that is not JSON."""
    reply = app_client.post("/ask", content=b"not json", headers={"Content-Type": "text/plain"})
    assert reply.status_code == 422
    assert answer.calls == []


def test_local_mode_without_model_is_503_before_the_graph(
    app_client: TestClient, answer: Recorder
) -> None:
    """Fails an app that calls the graph first or words the 503 differently."""
    reply = app_client.post("/ask", json={**GOOD_BODY, "mode": "local"})
    assert (reply.status_code, reply.json()) == (503, LOCAL_UNCONFIGURED)
    assert answer.calls == []


def test_cloud_mode_without_key_is_503_before_the_graph(
    monkeypatch: pytest.MonkeyPatch, app_client: TestClient, answer: Recorder
) -> None:
    """Fails an app that skips the configuration check for the cloud mode."""
    monkeypatch.setenv("SF_LLM_PROVIDER", "nvidia")
    reply = app_client.post("/ask", json=GOOD_BODY)
    assert (reply.status_code, reply.json()) == (503, CLOUD_UNCONFIGURED)
    assert answer.calls == []


@pytest.mark.parametrize(
    ("error", "status", "detail", "retry_after"),
    [
        (LLMError("rate_limited", "slow down"), 503, "LLM unavailable", "20"),
        (LLMError("timeout", "late"), 503, "LLM unavailable", None),
        (LLMError("bad_output", "junk"), 503, "LLM unavailable", None),
        (LLMError("http", "down"), 503, "LLM unavailable", None),
        (LLMError("not_configured", "Cloud mode is not configured."), 503, "SAME", None),
        (RetrievalError("index missing"), 503, "Qdrant unavailable", None),
        (QueryError("db down"), 503, "Postgres unavailable", None),
        (QueryParamsError("bad params"), 503, "Postgres unavailable", None),
        (TimeoutError("inner"), 500, "Internal error", None),
    ],
    ids=[
        "rate_limited",
        "timeout",
        "bad_output",
        "http",
        "not_configured",
        "retrieval",
        "query",
        "query_params",
        "bare-timeout",
    ],
)
def test_error_table(
    error: Exception,
    status: int,
    detail: str,
    retry_after: str | None,
    app_client: TestClient,
    answer: Recorder,
) -> None:
    """Fails an app mapping a kind wrongly, adding Retry-After to other kinds, or 503 for a bug."""
    answer.outcome = error
    reply = app_client.post("/ask", json=GOOD_BODY)
    assert reply.status_code == status
    assert reply.json() == {"detail": str(error) if detail == "SAME" else detail}
    assert reply.headers.get("retry-after") == retry_after


def test_unexpected_error_is_500_and_logs_only_the_type(
    caplog: pytest.LogCaptureFixture, app_client: TestClient, answer: Recorder
) -> None:
    """Fails an app that logs the message, a traceback, or says more than 'Internal error'."""
    marker = "marker-" + "q7x2"
    answer.outcome = RuntimeError(marker)
    with caplog.at_level(logging.DEBUG):
        reply = app_client.post("/ask", json=GOOD_BODY)
    assert (reply.status_code, reply.json()) == (500, {"detail": "Internal error"})
    own = [r for r in caplog.records if r.name == "orchestrator.app"]
    assert sum("RuntimeError" in r.getMessage() for r in own) == 1
    assert all(r.exc_info is None for r in own)
    assert marker not in caplog.text
    assert "Traceback" not in caplog.text


def test_time_cap_turns_a_stuck_graph_into_503(
    monkeypatch: pytest.MonkeyPatch, app_client: TestClient, answer: Recorder
) -> None:
    """Fails an app that waits for the graph without a cap or maps the cap to 500."""
    monkeypatch.setattr(orchestrator.app, "ASK_TIMEOUT_S", 0.05)
    release = threading.Event()
    hang_limit_s = 60

    def stuck(graphs: Any, request: AskRequest, deadline: float) -> AskResponse:
        release.wait(hang_limit_s)
        return make_response()

    monkeypatch.setattr(orchestrator.graph, "answer", stuck)
    try:
        reply = app_client.post("/ask", json=GOOD_BODY)
    finally:
        release.set()
    assert (reply.status_code, reply.json()) == (503, {"detail": "LLM unavailable"})


def test_success_sets_latency_and_mode_and_passes_the_request(
    monkeypatch: pytest.MonkeyPatch, app_client: TestClient
) -> None:
    """Fails an app that returns the graph's latency or mode, or passes another request."""
    monkeypatch.setenv("SF_LLM_LOCAL_MODEL", "tiny-model")
    seen: dict[str, Any] = {}

    def fake(graphs: Any, request: AskRequest, deadline: float) -> AskResponse:
        seen["request"] = request
        seen["left"] = deadline - time.monotonic()
        try:
            asyncio.get_running_loop()
            seen["on_loop"] = True
        except RuntimeError:
            seen["on_loop"] = False
        return make_response(latency_ms=0, mode="cloud")

    monkeypatch.setattr(orchestrator.graph, "answer", fake)
    body = {"question": GOOD_BODY["question"], "mode": "local", "thread_id": "t-1"}
    reply = app_client.post("/ask", json=body)
    assert reply.status_code == 200
    got = reply.json()
    assert got["mode"] == "local"
    assert isinstance(got["latency_ms"], int) and got["latency_ms"] >= 0
    expected = make_response().model_dump(mode="json")
    for name in ("mode", "latency_ms"):
        got.pop(name), expected.pop(name)
    assert got == expected
    assert seen["request"] == AskRequest(**body)
    assert 0.9 * 88 <= seen["left"] <= 88
    assert seen["on_loop"] is False


def test_success_replaces_a_stale_latency(app_client: TestClient, answer: Recorder) -> None:
    """Fails an app that passes the graph's latency_ms through."""
    stale = 987_654_321
    answer.outcome = make_response(latency_ms=stale)
    reply = app_client.post("/ask", json=GOOD_BODY)
    assert reply.status_code == 200
    assert reply.json()["latency_ms"] < stale


@pytest.fixture
def import_report() -> Callable[[], dict[str, Any]]:
    def run() -> dict[str, Any]:
        code = (
            "import json, logging, os\n"
            "import orchestrator.app\n"
            f"names = {list(('HF_HUB_OFFLINE', *TRACING_NAMES))!r}\n"
            "out = {n: os.environ[n] for n in names}\n"
            "out['httpx'] = logging.getLogger('httpx').level\n"
            "print(json.dumps(out))\n"
        )
        env = {**os.environ, "HF_HUB_OFFLINE": "0", **{n: "true" for n in TRACING_NAMES}}
        done = subprocess.run(
            [sys.executable, "-c", code],
            env=env,
            cwd=REPO_ROOT,
            timeout=SUBPROCESS_LIMIT_S,
            capture_output=True,
            text=True,
        )
        assert done.returncode == 0, done.stderr[-500:]
        return json.loads(done.stdout.strip().splitlines()[-1])

    return run


def test_import_pins_offline_and_tracing_off(import_report: Callable[[], dict[str, Any]]) -> None:
    """Fails an app that leaves a tracing variable or the hub online after import."""
    report = import_report()
    assert report["HF_HUB_OFFLINE"] == "1"
    assert [report[name] for name in TRACING_NAMES] == ["false"] * 4
    assert report["httpx"] == logging.WARNING
