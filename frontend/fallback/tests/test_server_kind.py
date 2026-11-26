"""Tests for client.server_kind: which server (mock, live or unknown) answers /openapi.json."""

import asyncio
from typing import Any

import httpx
import pytest

from frontend.fallback import client
from frontend.fallback.tests.conftest import (
    LIVE_TITLE,
    MOCK_TITLE,
    FakeApi,
    Handler,
    raising,
    respond,
)
from orchestrator import mock_server

BASE = "http://127.0.0.1:8000"


def run_kind(handler: Handler, base: str = BASE) -> Any:
    async def go() -> Any:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            return await client.server_kind(http, base)

    return asyncio.run(go())


def titled(title: Any) -> Handler:
    return respond(body={"info": {"title": title}})


@pytest.mark.parametrize(("title", "kind"), [(MOCK_TITLE, "mock"), (LIVE_TITLE, "live")])
def test_exact_titles_name_the_server(title: str, kind: str) -> None:
    """Catches a swapped or mistyped title mapping."""
    assert run_kind(titled(title)) == kind


@pytest.mark.parametrize(
    "handler",
    [
        respond(500, {"info": {"title": MOCK_TITLE}}),
        respond(404, {"info": {"title": MOCK_TITLE}}),
        lambda _r: httpx.Response(200, text="not json"),
        respond(body=[{"info": {"title": MOCK_TITLE}}]),
        respond(body={"openapi": "3.1.0"}),
        respond(body={"info": {}}),
        respond(body={"info": "x"}),
        titled(MOCK_TITLE.lower()),
        titled(LIVE_TITLE + " "),
        titled(7),
        titled(None),
        titled("Other API"),
        raising(httpx.ConnectError("down")),
        raising(httpx.ReadTimeout("slow")),
    ],
)
def test_anything_else_is_unknown_and_never_raises(handler: Handler) -> None:
    """Catches an error, a guess, or a loose title match instead of 'unknown'."""
    assert run_kind(handler) == "unknown"


@pytest.mark.parametrize("base", ["http://", "ftp://host", "host-without-scheme"])
def test_bad_base_address_is_unknown(base: str) -> None:
    """Catches a raised error for an unusable SF_API_BASE.

    Uses the real client: it refuses these addresses before it opens any connection.
    """

    async def go() -> Any:
        async with client.make_client() as http:
            return await client.server_kind(http, base)

    assert asyncio.run(go()) == "unknown"


@pytest.mark.parametrize(("base", "root"), [(BASE + "/", BASE), (BASE + "/api//", BASE + "/api")])
def test_requests_openapi_json_without_doubled_slashes(base: str, root: str) -> None:
    """Catches a wrong path, method or a doubled slash from the base."""
    api = FakeApi()
    run_kind(api.handle, base=base)
    request = api.requests[0]
    assert request.method == "GET"
    assert str(request.url) == root + "/openapi.json"
    assert request.extensions["timeout"]["read"] == client.HEALTH_TIMEOUT_S


def test_mock_title_constant_matches_the_real_mock_server() -> None:
    """Catches a constant that drifts from the mock server's own title."""
    assert client.MOCK_API_TITLE == mock_server.app.title

    async def go() -> Any:
        transport = httpx.ASGITransport(app=mock_server.app)
        async with httpx.AsyncClient(transport=transport) as http:
            return await client.server_kind(http, BASE)

    assert asyncio.run(go()) == "mock"


def test_live_title_constant_matches_the_real_orchestrator() -> None:
    """Catches a constant that drifts from the real API's title."""
    from langgraph.checkpoint.memory import InMemorySaver

    from orchestrator import app as orchestrator_app

    real = orchestrator_app.create_app(checkpointer=InMemorySaver(), warm_up=False)
    assert client.LIVE_API_TITLE == real.title
