"""Tests for the dashboard HTTP client: requests, replies, friendly errors and time limits."""

import asyncio
import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from frontend.fallback import client
from frontend.fallback.tests.conftest import (
    HEALTH_OK,
    LOCAL_NOT_CONFIGURED,
    FakeApi,
    Handler,
    ask_reply,
    chart,
    citation,
    raising,
    respond,
    rows,
)
from orchestrator import mock_server
from orchestrator.api_contract import (
    MAX_CHART_ROWS,
    MAX_CITATION_CHARS,
    AskResponse,
    HealthResponse,
)

BASE = "http://127.0.0.1:8000"
LIMIT_PADDING_S = 1
ECHO_MARKER = "echo-marker-" + "7f3a"


def mock_client(handler: Handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def run_ask(
    handler: Handler,
    question: str = "q",
    mode: Any = "cloud",
    thread_id: str | None = None,
    base: str = BASE,
) -> Any:
    async def go() -> Any:
        async with mock_client(handler) as http:
            return await client.ask(http, base, question, mode, thread_id)

    return asyncio.run(go())


def run_health(handler: Handler, base: str = BASE) -> Any:
    async def go() -> Any:
        async with mock_client(handler) as http:
            return await client.health(http, base)

    return asyncio.run(go())


def text_reply(status: int, text: str, **kwargs: Any) -> Handler:
    return lambda _request: httpx.Response(status, text=text, **kwargs)


def never_finishing_body() -> httpx.Response:
    gate = asyncio.Event()

    async def body() -> Any:
        await gate.wait()
        yield b"{}"

    return httpx.Response(200, headers={"content-type": "application/json"}, content=body())


def fake_clock(*readings: float) -> Callable[[], float]:
    """Each call returns the next reading; the last one repeats."""
    values = list(readings)

    def now() -> float:
        return values.pop(0) if len(values) > 1 else values[0]

    return now


# --- constants and address ---


def test_limits_and_default_address_are_fixed_by_the_contract() -> None:
    """Catches a read limit below the server cap or a changed default address."""
    assert client.ASK_TIMEOUT_S == 95
    assert client.DEFAULT_API_BASE == "http://127.0.0.1:8000"


def test_api_base_unset_gives_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(client.API_BASE_VARIABLE, raising=False)
    assert client.api_base() == client.DEFAULT_API_BASE


def test_api_base_empty_gives_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """Catches returning an empty base when the variable is an empty string."""
    monkeypatch.setenv(client.API_BASE_VARIABLE, "")
    assert client.api_base() == client.DEFAULT_API_BASE


def test_api_base_returns_the_value_exactly(monkeypatch: pytest.MonkeyPatch) -> None:
    """Catches stripping a trailing slash or other rewriting of the value."""
    monkeypatch.setenv(client.API_BASE_VARIABLE, "http://host:1234/api/")
    assert client.api_base() == "http://host:1234/api/"


def test_api_base_is_read_on_every_call(monkeypatch: pytest.MonkeyPatch) -> None:
    """Catches reading the variable once at import time."""
    monkeypatch.setenv(client.API_BASE_VARIABLE, "http://a:1")
    assert client.api_base() == "http://a:1"
    monkeypatch.setenv(client.API_BASE_VARIABLE, "http://b:2")
    assert client.api_base() == "http://b:2"


# --- question check ---


@pytest.mark.parametrize("question", ["", "   ", "\n\t "])
def test_blank_question_is_empty_problem(question: str) -> None:
    assert client.question_problem(question) == client.EMPTY_QUESTION


def test_question_of_2000_characters_is_valid() -> None:
    assert client.question_problem("a" * 2000) is None


def test_question_of_2001_characters_is_too_long() -> None:
    """Catches reporting a long question as empty."""
    assert client.question_problem("a" * 2001) == client.LONG_QUESTION


def test_padding_is_not_counted_in_the_length() -> None:
    """Catches counting characters before stripping (the contract counts after)."""
    assert client.question_problem("  " + "a" * 2000 + "  ") is None


# --- ask request ---


def capture_ask(base: str = BASE, **kwargs: Any) -> httpx.Request:
    api = FakeApi()
    run_ask(api.handle, base=base, **kwargs)
    return api.requests[0]


def test_ask_sends_the_exact_body_and_method() -> None:
    request = capture_ask(question="q", mode="local", thread_id="t-1")
    assert request.method == "POST"
    assert json.loads(request.content) == {"question": "q", "mode": "local", "thread_id": "t-1"}
    assert request.headers["content-type"] == "application/json"


def test_ask_without_thread_sends_null() -> None:
    """Catches omitting the thread_id key."""
    request = capture_ask(question="q", thread_id=None)
    assert json.loads(request.content)["thread_id"] is None


def test_ask_sends_the_question_as_typed() -> None:
    """Catches stripping the question before sending."""
    request = capture_ask(question="  padded question  ")
    assert json.loads(request.content)["question"] == "  padded question  "


@pytest.mark.parametrize("base", [BASE, "http://127.0.0.1:9000/api"])
def test_ask_url_is_base_plus_path(base: str) -> None:
    """Catches dropping the path of a base address."""
    assert str(capture_ask(base=base).url) == base + "/ask"


SLASH_BASES = [
    ("http://127.0.0.1:8000/", "http://127.0.0.1:8000"),
    ("http://127.0.0.1:8000//", "http://127.0.0.1:8000"),
    ("http://127.0.0.1:9000/api/", "http://127.0.0.1:9000/api"),
]


@pytest.mark.parametrize(("base", "root"), SLASH_BASES)
def test_ask_url_ignores_trailing_slashes_on_the_base(base: str, root: str) -> None:
    """Catches building //ask from a base address with trailing slashes."""
    assert str(capture_ask(base=base).url) == root + "/ask"


def test_ask_carries_read_and_connect_timeouts() -> None:
    """Catches a missing per-request timeout or a shared connect timeout."""
    timeout = capture_ask().extensions["timeout"]
    assert timeout["read"] == 95
    assert timeout["connect"] == 5


def test_ask_valid_body_gives_an_ask_response() -> None:
    body = ask_reply(
        outcome="not_found",
        citations=[citation(ticker=None)],
        chart=chart("line"),
        route=["rag", "sql"],
        warnings=["careful"],
    )
    result = run_ask(respond(body=body))
    assert isinstance(result, AskResponse)
    assert result.model_dump(mode="json") == body


# --- mock server ---


def server_client() -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=mock_server.app)
    return httpx.AsyncClient(transport=transport, base_url="http://test")


def ask_server(question: str, mode: Any = "cloud", base: str = "http://test") -> Any:
    async def go() -> Any:
        async with server_client() as http:
            return await client.ask(http, base, question, mode, None)

    return asyncio.run(go())


def test_server_answers_when_the_base_address_ends_with_a_slash() -> None:
    """Catches sending //ask when the base address has a trailing slash."""
    result = ask_server("What was revenue in 2023?", base="http://test/")
    assert isinstance(result, AskResponse)


def test_server_answers_a_revenue_question_with_sources() -> None:
    result = ask_server("What was revenue in 2023?")
    assert isinstance(result, AskResponse)
    assert result.outcome == "answered"
    assert result.citations
    assert "rag" in result.route


def test_server_answers_a_late_question_with_a_bar_chart() -> None:
    result = ask_server("Which invoices are late?")
    assert isinstance(result, AskResponse)
    assert result.chart is not None
    assert result.chart.chart_type == "bar"
    assert "sql" in result.route


def test_server_local_mode_gives_the_failure_line() -> None:
    """Catches replacing the server detail with a generic line."""
    result = ask_server("What was revenue in 2023?", mode="local")
    assert result == client.Failure(LOCAL_NOT_CONFIGURED)


def test_server_health_reports_components() -> None:
    async def go() -> Any:
        async with server_client() as http:
            return await client.health(http, "http://test")

    result = asyncio.run(go())
    assert isinstance(result, HealthResponse)
    assert result.status in {"ok", "degraded"}
    assert set(result.components.model_dump()) == {"llm", "qdrant", "postgres"}


# --- transport errors ---

TRANSPORT_CASES = [
    (httpx.ConnectError("x"), client.UNREACHABLE),
    (httpx.ReadTimeout("x"), client.TIMED_OUT),
    (httpx.ConnectTimeout("x"), client.TIMED_OUT),
    (httpx.UnsupportedProtocol("x"), client.BAD_ADDRESS),
]


@pytest.mark.parametrize(("error", "line"), TRANSPORT_CASES)
def test_ask_transport_error_gives_friendly_line(error: Exception, line: str) -> None:
    assert run_ask(raising(error)) == client.Failure(line)


@pytest.mark.parametrize(("error", "line"), TRANSPORT_CASES)
def test_health_transport_error_gives_friendly_line(error: Exception, line: str) -> None:
    assert run_health(raising(error)) == client.Failure(line)


@pytest.mark.parametrize(
    "base",
    ["http://[::1", "ftp://host", "host-without-scheme", "http://", "/"],
)
def test_unusable_base_gives_bad_address(base: str) -> None:
    """Catches letting InvalidURL or UnsupportedProtocol escape.

    Uses the real client: it refuses these addresses before it opens any connection.
    """

    async def call() -> AskResponse | client.Failure:
        async with client.make_client() as http:
            return await client.ask(http, base, "q", "cloud", None)

    assert asyncio.run(call()) == client.Failure(client.BAD_ADDRESS)


def test_other_http_error_is_unreadable() -> None:
    """Catches treating a non-transport HTTP error as unreachable."""
    assert run_ask(raising(httpx.DecodingError("x"))) == client.Failure(client.UNREADABLE)


# --- 503 detail ---

UNAVAILABLE_CASES = [
    ({}, "LLM unavailable"),
    ({"Retry-After": "20"}, "LLM unavailable (try again in 20 seconds)"),
    ({"Retry-After": "1"}, "LLM unavailable (try again in 1 second)"),
    ({"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}, "LLM unavailable"),
    ({"Retry-After": "20s"}, "LLM unavailable"),
    ({"Retry-After": "-5"}, "LLM unavailable"),
]


@pytest.mark.parametrize(("headers", "message"), UNAVAILABLE_CASES)
def test_503_detail_with_retry_after(headers: dict[str, str], message: str) -> None:
    """Catches changing the detail text or mishandling Retry-After forms."""
    handler = respond(503, {"detail": "LLM unavailable"}, headers=headers)
    assert run_ask(handler) == client.Failure(message)


def test_503_not_json_gives_unavailable() -> None:
    assert run_ask(text_reply(503, "<html>down</html>")) == client.Failure(client.UNAVAILABLE)


def test_503_not_json_still_adds_retry_after() -> None:
    handler = text_reply(503, "down", headers={"Retry-After": "20"})
    expected = client.UNAVAILABLE + " (try again in 20 seconds)"
    assert run_ask(handler) == client.Failure(expected)


def test_503_list_detail_gives_unavailable() -> None:
    """Catches showing a non-string detail."""
    assert run_ask(respond(503, {"detail": ["x"]})) == client.Failure(client.UNAVAILABLE)


# --- other statuses ---


def test_413_gives_too_large_with_json_or_not() -> None:
    expected = client.Failure(client.TOO_LARGE)
    assert run_ask(respond(413, {"detail": "big"})) == expected
    assert run_ask(text_reply(413, "big")) == expected


def test_422_hides_the_echoed_input() -> None:
    """Catches showing the validation list, which echoes what was typed."""
    body = {"detail": [{"type": "x", "loc": ["body"], "msg": "bad", "input": ECHO_MARKER}]}
    result = run_ask(respond(422, body))
    assert result == client.Failure(client.INVALID)
    assert ECHO_MARKER not in result.message


def test_422_not_json_gives_invalid() -> None:
    assert run_ask(text_reply(422, "no")) == client.Failure(client.INVALID)


def test_500_gives_internal_with_json_or_not() -> None:
    expected = client.Failure(client.INTERNAL)
    assert run_ask(respond(500, {"detail": "boom " + ECHO_MARKER})) == expected
    assert run_ask(text_reply(500, "boom")) == expected


def test_404_gives_unexpected_status_with_the_code() -> None:
    expected = client.UNEXPECTED_STATUS.format(status=404)
    assert run_ask(respond(404, {"detail": "nope"})) == client.Failure(expected)


# --- 200 body checks ---


def test_200_not_json_is_unreadable() -> None:
    assert run_ask(text_reply(200, "not json")) == client.Failure(client.UNREADABLE)


def test_200_missing_fields_is_unreadable() -> None:
    assert run_ask(respond(body={"answer": "x"})) == client.Failure(client.UNREADABLE)


def test_chart_of_501_rows_is_unreadable() -> None:
    """Catches skipping the contract row limit."""
    body = ask_reply(chart=chart(data=rows(MAX_CHART_ROWS + 1)))
    assert run_ask(respond(body=body)) == client.Failure(client.UNREADABLE)


def test_chart_of_500_rows_is_parsed() -> None:
    """Catches an off-by-one on the row limit."""
    body = ask_reply(chart=chart(data=rows(MAX_CHART_ROWS)))
    result = run_ask(respond(body=body))
    assert isinstance(result, AskResponse)
    assert len(result.chart.data) == MAX_CHART_ROWS


def test_citation_text_of_501_characters_is_unreadable() -> None:
    body = ask_reply(citations=[citation(text="a" * (MAX_CITATION_CHARS + 1))])
    assert run_ask(respond(body=body)) == client.Failure(client.UNREADABLE)


# --- health ---


@pytest.mark.parametrize("status", ["ok", "degraded"])
def test_health_bodies_parse(status: str) -> None:
    body = {"status": status, "components": {**HEALTH_OK["components"], "qdrant": "down"}}
    result = run_health(respond(body=body))
    assert isinstance(result, HealthResponse)
    assert result.status == status
    assert result.components.qdrant == "down"


def test_health_request_is_a_get_on_the_health_path() -> None:
    api = FakeApi()
    run_health(api.handle, base="http://127.0.0.1:9000/api")
    request = api.requests[0]
    assert request.method == "GET"
    assert str(request.url) == "http://127.0.0.1:9000/api/health"
    assert request.extensions["timeout"]["read"] == client.HEALTH_TIMEOUT_S


@pytest.mark.parametrize(("base", "root"), SLASH_BASES)
def test_health_url_ignores_trailing_slashes_on_the_base(base: str, root: str) -> None:
    """Catches building //health from a base address with trailing slashes."""
    api = FakeApi()
    run_health(api.handle, base=base)
    assert str(api.requests[0].url) == root + "/health"


def test_health_unparsable_is_unreadable() -> None:
    assert run_health(text_reply(200, "nope")) == client.Failure(client.UNREADABLE)


def test_health_500_gives_unexpected_status() -> None:
    expected = client.UNEXPECTED_STATUS.format(status=500)
    assert run_health(respond(500, {"detail": "x"})) == client.Failure(expected)


def test_ask_and_health_use_the_client_they_are_given(fake_api: FakeApi) -> None:
    """Catches ask and health building their own client instead of using the one passed."""

    async def go() -> tuple[Any, Any]:
        async with client.make_client() as http:
            return (
                await client.ask(http, BASE, "q", "cloud", None),
                await client.health(http, BASE),
            )

    answer, status = asyncio.run(go())
    assert isinstance(answer, AskResponse)
    assert isinstance(status, HealthResponse)
    assert fake_api.health_calls() == 1


# --- time limits ---


def test_ask_body_that_never_finishes_times_out(monkeypatch: pytest.MonkeyPatch) -> None:
    """Catches a limit that stops at the headers instead of covering the whole body read."""
    monkeypatch.setattr(client, "ASK_TIMEOUT_S", 0.05)
    result = run_ask(lambda _request: never_finishing_body())
    assert result == client.Failure(client.TIMED_OUT)


def test_health_body_that_never_finishes_times_out(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(client, "HEALTH_TIMEOUT_S", 0.05)
    result = run_health(lambda _request: never_finishing_body())
    assert result == client.Failure(client.TIMED_OUT)


def test_reply_after_the_limit_on_the_monotonic_clock_times_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Catches a missing second check against the monotonic clock."""
    late = client.ASK_TIMEOUT_S + LIMIT_PADDING_S
    monkeypatch.setattr(client, "monotonic", fake_clock(0.0, late))
    assert run_ask(respond(body=ask_reply())) == client.Failure(client.TIMED_OUT)


def test_reply_exactly_at_the_limit_is_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    """Catches using >= instead of 'more than the limit'."""
    monkeypatch.setattr(client, "monotonic", fake_clock(0.0, client.ASK_TIMEOUT_S))
    assert isinstance(run_ask(respond(body=ask_reply())), AskResponse)


def test_health_reply_after_the_limit_times_out(monkeypatch: pytest.MonkeyPatch) -> None:
    late = client.HEALTH_TIMEOUT_S + LIMIT_PADDING_S
    monkeypatch.setattr(client, "monotonic", fake_clock(0.0, late))
    assert run_health(respond(body=HEALTH_OK)) == client.Failure(client.TIMED_OUT)
