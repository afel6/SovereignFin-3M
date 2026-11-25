"""Shared stand-ins for the backend tests: the LLM transport script, canned replies, env cleanup,
and the POST /ask body-cap helpers and 422 cases used for both the server and the mock."""

import asyncio
import json
from collections.abc import Callable, Iterable, Iterator
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from pydantic import BaseModel

import orchestrator.llm as llm

KEY = "nvapi" + "-" + "k" * 40
NVIDIA_URL = "https://integrate.api.nvidia.com/v1/chat/completions"
LOCAL_MSG = "Local mode is not configured on this machine."
NVIDIA_MSG = "Cloud mode is not configured: set NVIDIA_API_KEY."
COMPAT_MSG = "Cloud mode is not configured: set SF_LLM_BASE_URL and SF_LLM_API_KEY."
UNKNOWN_MSG = (
    "Cloud mode is not configured: set SF_LLM_PROVIDER to nvidia, openai_compatible or stub."
)
ENV_VARS = (
    "SF_LLM_PROVIDER",
    "NVIDIA_API_KEY",
    "SF_LLM_BASE_URL",
    "SF_LLM_API_KEY",
    "SF_LLM_LOCAL_MODEL",
    "SF_LLM_FAST_MODEL",
    "SF_LLM_STRONG_MODEL",
    "OLLAMA_HOST",
)
SERVER_ENV_VARS = (*ENV_VARS, "DATABASE_URL", "QDRANT_URL", "PGHOSTADDR", "PGSERVICE")
SYSTEM = "You are a test."
USER = "Say hi."
BASE_MESSAGES = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": USER}]
VALID = '{"answer_text": "hi", "score": 3}'


class Answer(BaseModel):
    answer_text: str
    score: int


def clear_env(monkeypatch: pytest.MonkeyPatch, names: Iterable[str]) -> None:
    """Delete each named environment variable for the test, whether or not it is set."""
    for name in names:
        monkeypatch.delenv(name, raising=False)


class Script:
    """MockTransport handler: pops scripted responses or exceptions and records each request."""

    def __init__(self, items: Iterable[Any], on_request: Callable[[], None] | None = None) -> None:
        self.items = list(items)
        self.requests: list[Any] = []
        self.on_request = on_request

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        self.requests.append(
            SimpleNamespace(url=str(request.url), headers=request.headers, body=body)
        )
        if self.on_request is not None:
            self.on_request()
        if not self.items:
            pytest.fail("more requests than scripted")
        item = self.items.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def no_request(request: httpx.Request) -> httpx.Response:
    pytest.fail("no request expected")


def ok(content: Any, **extra: Any) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": content, **extra}}]})


def text(**kw: Any) -> str:
    return llm.complete_text(SYSTEM, USER, **kw)


def js(**kw: Any) -> Answer:
    return llm.complete_json(SYSTEM, USER, Answer, **kw)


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


def post_padded(client: Any, size: int, **kwargs: Any) -> Any:
    headers = {**JSON_HEADERS, **kwargs.pop("headers", {})}
    return client.post("/ask", content=padded_body(size), headers=headers, **kwargs)


def assert_too_large(reply: Any) -> None:
    assert reply.status_code == 413
    assert reply.json() == TOO_LARGE
    assert reply.headers["content-type"] == "application/json"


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


def run_raw(app: Any, headers: list[tuple[bytes, bytes]], max_calls: int) -> tuple[int | None, int]:
    """Run one raw request whose body is 1 KiB chunks; returns (status, receive calls)."""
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


JSON_INVALID_REPLY = {
    "detail": [{"type": "json_invalid", "loc": ["body", 0], "msg": "JSON decode error"}]
}

LONE_SURROGATE_BODIES = [
    pytest.param(b'{"question": "\\ud800"}', id="question"),
    pytest.param(b'{"question": "ok", "mode": "\\ud800"}', id="mode"),
    pytest.param(b'{"question": "ok", "thread_id": "\\ud800"}', id="thread_id"),
]

UNPARSABLE_BODIES = [
    pytest.param(b'{"question": "ok\xff"}', id="invalid-utf8"),
    pytest.param(b'{"question": "\xc3"}', id="truncated-utf8"),
    pytest.param(b'{"question": "ok", "x": ' + b"1" * 5000 + b"}", id="int-over-4300-digits"),
    pytest.param(
        b'{"question": "ok", "x": ' + b"[" * 15000 + b"]" * 15000 + b"}", id="nesting-too-deep"
    ),
]

ECHO_CASES = [
    pytest.param(json.dumps({"question": "q" * 2001}).encode(), "q" * 50, id="2001-chars"),
    pytest.param(
        json.dumps({"question": "q" * 15000 + "ECHO-MARK"}).encode(), "ECHO-MARK", id="15000-chars"
    ),
    pytest.param(
        json.dumps({"question": "ok", "mode": "remote"}).encode(), "remote", id="mode-remote"
    ),
    pytest.param(b"not json", "not json", id="not-json"),
]

DETAIL_CASES = [
    pytest.param(
        {},
        [{"type": "missing", "loc": ["body", "question"], "msg": "Field required"}],
        id="missing",
    ),
    pytest.param(
        {"question": "ok", "thread_id": "a$b"},
        [
            {
                "type": "string_pattern_mismatch",
                "loc": ["body", "thread_id"],
                "msg": "String should match pattern '^[A-Za-z0-9_-]{0,64}$'",
            }
        ],
        id="thread-symbol",
    ),
]
