"""GET /health: always 200, each component up or down from its own probe."""

import contextlib
import os
from typing import Any

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

import orchestrator.app
import orchestrator.llm
import rag_engine.api
from rag_engine.store import RetrievalError

COMPONENTS = ("llm", "qdrant", "postgres")
DATABASE_URL = "postgresql://u:" + "pw" + "-" + "x@127.0.0.1:5432/x"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in list(os.environ):
        if name.startswith("SF_LLM_"):
            monkeypatch.delenv(name)
    for name in ("DATABASE_URL", "QDRANT_URL", "PGHOSTADDR", "PGSERVICE", "NVIDIA_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SF_LLM_PROVIDER", "stub")


def patch_probes(monkeypatch: pytest.MonkeyPatch, **states: bool) -> None:
    for name in COMPONENTS:
        up = states.get(name, True)
        monkeypatch.setattr(orchestrator.app, f"_{name}_up", lambda up=up: up)


def test_all_up_is_ok(monkeypatch: pytest.MonkeyPatch, app_client: TestClient) -> None:
    """Fails an app that reports another body shape or status for a healthy system."""
    patch_probes(monkeypatch)
    reply = app_client.get("/health")
    assert reply.status_code == 200
    assert reply.json() == {
        "status": "ok",
        "components": {"llm": "up", "qdrant": "up", "postgres": "up"},
    }


@pytest.mark.parametrize("down", COMPONENTS)
def test_one_down_is_degraded_with_200(
    down: str, monkeypatch: pytest.MonkeyPatch, app_client: TestClient
) -> None:
    """Fails an app that answers 503 or marks the wrong component down."""
    patch_probes(monkeypatch, **{down: False})
    reply = app_client.get("/health")
    assert reply.status_code == 200
    body = reply.json()
    assert body["status"] == "degraded"
    assert body["components"] == {n: "down" if n == down else "up" for n in COMPONENTS}


def test_llm_probe_is_true_for_the_stub() -> None:
    """Fails a probe that needs a key for the stub provider."""
    assert orchestrator.app._llm_up() is True


def test_llm_probe_is_false_without_a_key_and_sends_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fails a probe that calls the model to find out."""

    def refuse(request: httpx.Request) -> httpx.Response:
        pytest.fail("the LLM probe made a request")

    monkeypatch.setattr(orchestrator.llm, "_transport", httpx.MockTransport(refuse))
    monkeypatch.setenv("SF_LLM_PROVIDER", "nvidia")
    assert orchestrator.app._llm_up() is False


def fake_search(monkeypatch: pytest.MonkeyPatch, outcome: Exception | None) -> list[Any]:
    calls: list[Any] = []

    def search(*args: Any, **kwargs: Any) -> list[Any]:
        calls.append((args, kwargs))
        if outcome is not None:
            raise outcome
        return []

    monkeypatch.setattr(rag_engine.api, "search", search)
    return calls


def test_qdrant_probe_is_down_when_the_index_is_missing(
    monkeypatch: pytest.MonkeyPatch, app_client: TestClient
) -> None:
    """Fails a probe that lets RetrievalError escape or counts it as up."""
    fake_search(monkeypatch, RetrievalError("index missing"))
    assert orchestrator.app._qdrant_up() is False
    monkeypatch.setattr(orchestrator.app, "_llm_up", lambda: True)
    monkeypatch.setattr(orchestrator.app, "_postgres_up", lambda: True)
    reply = app_client.get("/health")
    assert reply.status_code == 200
    assert reply.json()["components"]["qdrant"] == "down"
    assert reply.json()["status"] == "degraded"


def test_qdrant_probe_is_up_when_search_returns(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fails a probe that asks for another query or more than one passage."""
    calls = fake_search(monkeypatch, None)
    assert orchestrator.app._qdrant_up() is True
    assert calls == [(("health",), {"k": 1})]


def test_qdrant_probe_is_down_for_any_exception(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fails a probe that catches only RetrievalError."""
    fake_search(monkeypatch, ValueError("boom"))
    assert orchestrator.app._qdrant_up() is False


@pytest.mark.parametrize("url", [None, ""])
def test_postgres_probe_is_down_without_a_url_and_does_not_connect(
    url: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fails a probe that connects with an empty URL (libpq would use its defaults)."""
    calls: list[Any] = []
    monkeypatch.setattr(psycopg, "connect", lambda *a, **k: calls.append((a, k)))
    if url is not None:
        monkeypatch.setenv("DATABASE_URL", url)
    assert orchestrator.app._postgres_up() is False
    assert calls == []


def test_postgres_probe_connects_with_a_two_second_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fails a probe with another timeout or one that runs SQL instead of just connecting."""
    calls: list[Any] = []

    def connect(*args: Any, **kwargs: Any) -> Any:
        calls.append((args, kwargs))
        return contextlib.nullcontext()

    monkeypatch.setattr(psycopg, "connect", connect)
    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)
    assert orchestrator.app._postgres_up() is True
    assert calls == [((DATABASE_URL,), {"connect_timeout": 2})]


def test_postgres_probe_is_down_when_connect_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fails a probe that lets OperationalError escape."""

    def connect(*args: Any, **kwargs: Any) -> Any:
        raise psycopg.OperationalError("refused")

    monkeypatch.setattr(psycopg, "connect", connect)
    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)
    assert orchestrator.app._postgres_up() is False
