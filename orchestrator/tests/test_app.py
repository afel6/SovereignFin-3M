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
from orchestrator.tests.backend_fakes import SERVER_ENV_VARS, clear_env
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
    clear_env(monkeypatch, SERVER_ENV_VARS)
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


MAX_BODY = 32 * 1024
TOO_LARGE = {"detail": "Request body too large"}
JSON_HEADERS = {"Content-Type": "application/json"}
UI_ORIGIN = "http://localhost:5173"
CHUNK_BYTES = 1024


def padded_body(size: int) -> bytes:
    """A valid /ask body of exactly `size` bytes (the question strips to "ok")."""
    head, tail = b'{"question": "ok', b'"}'
    return head + b" " * (size - len(head) - len(tail)) + tail


def two_chunks(body: bytes) -> Iterator[bytes]:
    half = len(body) // 2
    yield body[:half]
    yield body[half:]


def post_padded(client: TestClient, size: int, **kwargs: Any) -> Any:
    headers = {**JSON_HEADERS, **kwargs.pop("headers", {})}
    return client.post("/ask", content=padded_body(size), headers=headers, **kwargs)


def assert_too_large(reply: Any) -> None:
    assert reply.status_code == 413
    assert reply.json() == TOO_LARGE
    assert reply.headers["content-type"] == "application/json"


def test_body_over_the_cap_is_413_by_content_length(
    app_client: TestClient, answer: Recorder
) -> None:
    """Fails an app that has no body cap or words the 413 differently."""
    assert_too_large(post_padded(app_client, MAX_BODY + 1))
    assert answer.calls == []


def test_body_at_the_cap_is_accepted(app_client: TestClient, answer: Recorder) -> None:
    """Fails an app whose cap is off by one and rejects exactly 32 KiB."""
    assert post_padded(app_client, MAX_BODY).status_code == 200
    assert len(answer.calls) == 1


def test_chunked_body_over_the_cap_is_413(app_client: TestClient, answer: Recorder) -> None:
    """Fails an app that checks only Content-Length and lets a chunked body through."""
    body = padded_body(MAX_BODY + 1)
    reply = app_client.post("/ask", content=two_chunks(body), headers=JSON_HEADERS)
    assert "content-length" not in reply.request.headers
    assert_too_large(reply)
    assert answer.calls == []


def test_chunked_body_at_the_cap_is_accepted(app_client: TestClient, answer: Recorder) -> None:
    """Fails an app that counts chunked bytes wrongly and rejects exactly 32 KiB."""
    body = padded_body(MAX_BODY)
    reply = app_client.post("/ask", content=two_chunks(body), headers=JSON_HEADERS)
    assert "content-length" not in reply.request.headers
    assert reply.status_code == 200
    assert len(answer.calls) == 1


def raw_scope(headers: list[tuple[bytes, bytes]]) -> dict[str, Any]:
    return {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/ask",
        "raw_path": b"/ask",
        "query_string": b"",
        "root_path": "",
        "headers": [(b"host", b"127.0.0.1"), (b"content-type", b"application/json"), *headers],
        "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 80),
    }


def run_raw(headers: list[tuple[bytes, bytes]], max_calls: int) -> tuple[int | None, int]:
    """Run one raw request whose body is 1 KiB chunks; returns (status, receive calls)."""
    app = create_app(checkpointer=InMemorySaver(), warm_up=False)
    calls = 0
    status: int | None = None

    async def receive() -> dict[str, Any]:
        nonlocal calls
        calls += 1
        return {
            "type": "http.request",
            "body": b"x" * CHUNK_BYTES,
            "more_body": calls <= max_calls,
        }

    async def send(message: dict[str, Any]) -> None:
        nonlocal status
        if message["type"] == "http.response.start":
            status = message["status"]

    asyncio.run(app(raw_scope(headers), receive, send))
    return status, calls


def test_chunked_body_is_not_read_past_the_cap() -> None:
    """Fails an app that reads the whole chunked body before answering 413."""
    status, calls = run_raw([(b"transfer-encoding", b"chunked")], max_calls=1000)
    assert status == 413
    assert calls == MAX_BODY // CHUNK_BYTES + 1


def test_declared_oversize_length_never_reads_the_body() -> None:
    """Fails an app that reads the body before checking the declared Content-Length."""
    status, calls = run_raw([(b"content-length", b"1000000000")], max_calls=1000)
    assert status == 413
    assert calls == 0


def test_foreign_host_beats_the_body_cap(answer: Recorder) -> None:
    """Fails an app that runs the body cap before the Host check."""
    with client_for("http://evil.example") as client:
        assert post_padded(client, MAX_BODY + 1).status_code == 400


def test_413_carries_the_cors_header_for_the_ui_origin(
    app_client: TestClient, answer: Recorder
) -> None:
    """Fails an app whose body cap sits outside the CORS layer so the UI cannot read the 413."""
    reply = post_padded(app_client, MAX_BODY + 1, headers={"Origin": UI_ORIGIN})
    assert reply.status_code == 413
    assert reply.headers["access-control-allow-origin"] == UI_ORIGIN


def test_long_question_within_its_own_bound_is_accepted(
    app_client: TestClient, answer: Recorder
) -> None:
    """Fails an app whose body cap is so low that a 2000-char question is rejected."""
    question = "q" * 2000
    assert app_client.post("/ask", json={"question": question}).status_code == 200
    assert answer.calls[0][1].question == question


def test_largest_valid_body_is_accepted(app_client: TestClient, answer: Recorder) -> None:
    """Fails an app whose cap refuses a body the contract accepts: 2000 astral characters sent
    as JSON escape pairs (12 bytes each) with a 64-character thread_id."""
    question = "\U0001f600" * 2000
    body = json.dumps({"question": question, "thread_id": "t" * 64}).encode()
    assert 16 * 1024 < len(body) <= MAX_BODY
    assert app_client.post("/ask", content=body, headers=JSON_HEADERS).status_code == 200
    assert answer.calls[0][1].question == question


@pytest.mark.parametrize(
    "raw",
    [
        b'{"question": "\\ud800"}',
        b'{"question": "ok", "mode": "\\ud800"}',
        b'{"question": "ok", "thread_id": "\\ud800"}',
    ],
    ids=["question", "mode", "thread_id"],
)
def test_lone_surrogate_is_422_not_500(
    raw: bytes, caplog: pytest.LogCaptureFixture, app_client: TestClient, answer: Recorder
) -> None:
    """Fails an app that crashes (500, traceback) when it encodes an error holding a surrogate."""
    with caplog.at_level(logging.DEBUG):
        reply = app_client.post("/ask", content=raw, headers=JSON_HEADERS)
    assert reply.status_code == 422
    assert reply.headers["content-type"] == "application/json"
    detail = reply.json()["detail"]
    assert isinstance(detail, list) and detail
    assert answer.calls == []
    assert all(r.exc_info is None and r.levelno < logging.ERROR for r in caplog.records)
    assert "Traceback" not in caplog.text


@pytest.mark.parametrize(
    "raw",
    [
        b'{"question": "ok\xff"}',
        b'{"question": "\xc3"}',
        b'{"question": "ok", "x": ' + b"1" * 5000 + b"}",
        b'{"question": "ok", "x": ' + b"[" * 15000 + b"]" * 15000 + b"}",
    ],
    ids=["invalid-utf8", "truncated-utf8", "int-over-4300-digits", "nesting-too-deep"],
)
def test_unparsable_body_is_422_json_invalid(
    raw: bytes, caplog: pytest.LogCaptureFixture, app_client: TestClient, answer: Recorder
) -> None:
    """Fails an app that answers an unparsable body with 400 or 500, not 422 json_invalid."""
    assert len(raw) <= MAX_BODY
    with caplog.at_level(logging.DEBUG):
        reply = app_client.post("/ask", content=raw, headers=JSON_HEADERS)
    assert reply.status_code == 422, (reply.status_code, reply.text)
    assert reply.json() == {
        "detail": [{"type": "json_invalid", "loc": ["body", 0], "msg": "JSON decode error"}]
    }
    assert answer.calls == []
    assert all(r.exc_info is None and r.levelno < logging.ERROR for r in caplog.records)
    assert "Traceback" not in caplog.text


@pytest.mark.parametrize(
    ("raw", "marker"),
    [
        (json.dumps({"question": "q" * 2001}).encode(), "q" * 50),
        (json.dumps({"question": "q" * 15000 + "ECHO-MARK"}).encode(), "ECHO-MARK"),
        (json.dumps({"question": "ok", "mode": "remote"}).encode(), "remote"),
        (b"not json", "not json"),
    ],
    ids=["2001-chars", "15000-chars", "mode-remote", "not-json"],
)
def test_422_never_echoes_input_or_ctx(
    raw: bytes, marker: str, app_client: TestClient, answer: Recorder
) -> None:
    """Fails an app that returns the rejected input or the error context in the 422."""
    reply = app_client.post("/ask", content=raw, headers=JSON_HEADERS)
    assert reply.status_code == 422
    detail = reply.json()["detail"]
    assert detail
    for item in detail:
        assert {"type", "loc", "msg"} <= item.keys()
        assert "input" not in item and "ctx" not in item
    assert marker not in reply.text


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (
            {},
            [{"type": "missing", "loc": ["body", "question"], "msg": "Field required"}],
        ),
        (
            {"question": "ok", "thread_id": "a$b"},
            [
                {
                    "type": "string_pattern_mismatch",
                    "loc": ["body", "thread_id"],
                    "msg": "String should match pattern '^[A-Za-z0-9_-]{0,64}$'",
                }
            ],
        ),
    ],
    ids=["missing", "thread-symbol"],
)
def test_422_detail_is_the_error_list_without_input_and_ctx(
    body: dict[str, Any], expected: list[dict[str, Any]], app_client: TestClient
) -> None:
    """Fails an app that drops type, loc or msg, or keeps input or ctx, in the 422 list."""
    reply = app_client.post("/ask", json=body)
    assert reply.status_code == 422
    assert reply.json() == {"detail": expected}
