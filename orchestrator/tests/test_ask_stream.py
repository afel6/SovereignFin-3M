"""POST /ask/stream: step events from the run's trace, then one answer or error event, and the /ask
guards as plain HTTP replies before any stream."""

import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

import orchestrator.app
import orchestrator.graph
from database.queries import QueryError
from orchestrator.api_contract import TRACE_ORDER, AskResponse, Citation, TraceStep
from orchestrator.app import create_app
from orchestrator.llm import LLMError
from orchestrator.tests.backend_fakes import (
    DETAIL_CASES,
    EVENT_STREAM,
    GOOD_BODY,
    JSON_HEADERS,
    JSON_INVALID_REPLY,
    LOCAL_MSG,
    MAX_BODY,
    REFUSED_QUESTION,
    STREAM,
    UNPARSABLE_BODIES,
    Recorder,
    assert_too_large,
    events_of,
    expected_events,
    make_response,
    padded_body,
    post,
    stub_env,  # noqa: F401 (an autouse fixture)
    two_chunks,
)
from orchestrator.tests.conftest import CANNED
from rag_engine.store import RetrievalError

HANG_GUARD_S = 60
LOCAL_UNCONFIGURED = {"detail": LOCAL_MSG}
FIXED_REPLY = make_response(
    answer="Net sales were €383.3 billion — “up” 3% [1].",
    citations=[Citation(id="c1", source="rag", ticker="AAPL", text="Net sales 383,285 – ü")],
    trace=[
        TraceStep(step=step, ms=7, status="ok")
        if step in ("plan", "rag", "write")
        else TraceStep(step=step, ms=0, status="skipped")
        for step in TRACE_ORDER
    ],
)
# The /ask entry of the OpenAPI document, which the stream route leaves as it was.
ASK_OPENAPI = {
    "post": {
        "operationId": "ask_ask_post",
        "requestBody": {
            "content": {
                "application/json": {"schema": {"$ref": "#/components/schemas/AskRequest"}}
            },
            "required": True,
        },
        "responses": {
            "200": {
                "content": {
                    "application/json": {"schema": {"$ref": "#/components/schemas/AskResponse"}}
                },
                "description": "Successful Response",
            },
            "422": {
                "content": {
                    "application/json": {
                        "schema": {"$ref": "#/components/schemas/HTTPValidationError"}
                    }
                },
                "description": "Validation Error",
            },
            "500": {
                "content": {
                    "application/json": {"schema": {"$ref": "#/components/schemas/ErrorDetail"}}
                },
                "description": "Internal Server Error",
            },
            "503": {
                "content": {
                    "application/json": {"schema": {"$ref": "#/components/schemas/ErrorDetail"}}
                },
                "description": "Service Unavailable",
            },
        },
        "summary": "Ask",
    }
}


def timeless(body: dict) -> dict:
    """The reply with its run times zeroed, to compare two runs of the same question."""
    return {**body, "latency_ms": 0, "trace": [{**item, "ms": 0} for item in body["trace"]]}


SAME_RUNS = [
    *(
        pytest.param(CANNED[name].question, CANNED[name].replies, CANNED[name].returns, id=name)
        for name in ("rag", "sql", "anomaly")
    ),
    pytest.param(REFUSED_QUESTION, (), {}, id="refused"),
]


@pytest.mark.parametrize(("question", "replies", "returns"), SAME_RUNS)
def test_steps_stream_as_they_run_and_the_answer_is_the_ask_reply(
    question, replies, returns, stub_llm, fake_engines, app_client, stepped_clock
):
    """Fails a stream that misorders steps, drops a running event, times a step with a clock of
    its own (its ends would not carry the trace's ms), answers unlike /ask (another filter, a
    field missing) or sends more after."""
    asked = post(app_client, stub_llm, fake_engines, question, replies, returns)
    streamed = post(app_client, stub_llm, fake_engines, question, replies, returns, path=STREAM)
    events = events_of(streamed)
    assert asked.status_code == 200
    assert events[-1][0] == "answer"
    assert timeless(events[-1][1]) == timeless(asked.json())
    assert events == expected_events(events[-1][1])
    ends = [data for _, data in events[:-1] if data["status"] not in ("running", "skipped")]
    assert [data["ms"] for data in ends] == [stepped_clock] * len(ends)
    assert ends or question == REFUSED_QUESTION


def test_answer_event_is_the_ask_body_byte_for_byte(monkeypatch, app_client):
    """Fails a stream that serialises the answer another way (escaped non-ASCII, spacing)."""
    monkeypatch.setattr(orchestrator.graph, "answer", Recorder(FIXED_REPLY))
    clock = SimpleNamespace(perf_counter=lambda: 0.0, monotonic=time.monotonic)
    monkeypatch.setattr(orchestrator.app, "time", clock)
    asked = app_client.post("/ask", json=GOOD_BODY)
    streamed = app_client.post(STREAM, json=GOOD_BODY)
    assert events_of(streamed)[-1][0] == "answer"
    assert streamed.content.split(b"\n\n")[-2].split(b"\n")[1] == b"data: " + asked.content


@pytest.mark.parametrize(
    ("error", "detail"),
    [
        (LLMError("rate_limited", "slow down"), "LLM unavailable"),
        (
            LLMError("not_configured", "Cloud mode is not configured."),
            "Cloud mode is not configured.",
        ),
        (RetrievalError("index missing"), "Qdrant unavailable"),
        (QueryError("db down"), "Postgres unavailable"),
        (RuntimeError("marker-" + "q7x2"), "Internal error"),
    ],
    ids=["rate_limited", "not_configured", "retrieval", "query", "unexpected"],
)
def test_a_failed_run_ends_with_one_error_event_worded_as_ask(
    error, detail, monkeypatch, app_client
):
    """Fails a stream that words a failure unlike /ask, ends with a status in place of an event,
    or sends anything after the error."""
    monkeypatch.setattr(orchestrator.graph, "answer", Recorder(error))
    asked = app_client.post("/ask", json=GOOD_BODY)
    assert asked.json() == {"detail": detail}
    assert events_of(app_client.post(STREAM, json=GOOD_BODY)) == [("error", {"detail": detail})]


def test_a_step_that_fails_has_no_end_event_and_the_error_ends_the_stream(
    stub_llm, fake_engines, app_client
):
    """Fails a stream that invents an end for the failed step or adds events after the error."""
    flow = CANNED["rag"]
    replies = [flow.replies[0], LLMError("http", "down")]
    events = events_of(
        post(app_client, stub_llm, fake_engines, flow.question, replies, flow.returns, path=STREAM)
    )
    steps = [(data["step"], data["status"]) for _, data in events[:-1]]
    assert steps == [
        ("plan", "running"),
        ("plan", "ok"),
        ("rag", "running"),
        ("rag", "ok"),
        ("write", "running"),
    ]
    assert events[-1] == ("error", {"detail": "LLM unavailable"})


def test_unconfigured_mode_is_an_error_event_worded_as_ask(answer, app_client):
    """Fails a stream that runs the graph without a configured mode or words it unlike /ask."""
    body = {**GOOD_BODY, "mode": "local"}
    assert app_client.post("/ask", json=body).json() == LOCAL_UNCONFIGURED
    assert events_of(app_client.post(STREAM, json=body)) == [("error", LOCAL_UNCONFIGURED)]
    assert answer.calls == []


def test_the_time_cap_ends_with_llm_unavailable_and_cancels_the_run(monkeypatch, app_client):
    """Fails a stream with no cap, another wording at the cap, or a run left going past it."""
    monkeypatch.setattr(orchestrator.app, "ASK_TIMEOUT_S", 0.05)
    release = threading.Event()
    cancels: list[threading.Event] = []

    def stuck(graphs, request, deadline, *, on_step, cancelled) -> AskResponse:
        cancels.append(cancelled)
        release.wait(HANG_GUARD_S)
        return FIXED_REPLY

    monkeypatch.setattr(orchestrator.graph, "answer", stuck)
    try:
        events = events_of(app_client.post(STREAM, json=GOOD_BODY))
    finally:
        release.set()
    assert events == [("error", {"detail": "LLM unavailable"})]
    assert cancels[0].is_set()


@pytest.mark.parametrize(("body", "expected"), DETAIL_CASES)
def test_invalid_body_is_the_ask_422_before_any_stream(body, expected, answer, app_client):
    """Fails a route that starts a stream for a body /ask refuses or words the 422 otherwise."""
    reply = app_client.post(STREAM, json=body)
    assert (reply.status_code, reply.json()) == (422, {"detail": expected})
    assert reply.headers["content-type"] == "application/json"
    assert answer.calls == []


@pytest.mark.parametrize("raw", UNPARSABLE_BODIES)
def test_unparsable_body_is_422_json_invalid(raw, answer, app_client):
    """Fails a route that answers a body json.loads cannot read with 400, 500 or a stream."""
    reply = app_client.post(STREAM, content=raw, headers=JSON_HEADERS)
    assert (reply.status_code, reply.json()) == (422, JSON_INVALID_REPLY)
    assert answer.calls == []


def test_foreign_host_is_400_before_any_stream(answer):
    """Fails a stream route outside the Host check."""
    app = create_app(checkpointer=InMemorySaver(), warm_up=False)
    with TestClient(app, base_url="http://evil.example", raise_server_exceptions=False) as client:
        reply = client.post(STREAM, json=GOOD_BODY)
    assert reply.status_code == 400
    assert answer.calls == []


def test_body_over_the_cap_is_413_by_content_length(answer, app_client):
    """Fails a stream route outside the /ask body cap."""
    assert_too_large(
        app_client.post(STREAM, content=padded_body(MAX_BODY + 1), headers=JSON_HEADERS)
    )
    assert answer.calls == []


def test_chunked_body_over_the_cap_is_413(answer, app_client):
    """Fails a cap that trusts a missing Content-Length on the stream route."""
    body = two_chunks(padded_body(MAX_BODY + 1))
    assert_too_large(app_client.post(STREAM, content=body, headers=JSON_HEADERS))
    assert answer.calls == []


def test_body_at_the_cap_is_streamed(answer, app_client):
    """Fails a cap that is one byte too tight on the stream route."""
    reply = app_client.post(STREAM, content=padded_body(MAX_BODY), headers=JSON_HEADERS)
    assert events_of(reply)[-1][0] == "answer"
    assert len(answer.calls) == 1


def test_ask_openapi_entry_is_unchanged_and_the_stream_is_documented(app_client):
    """Fails a change to the /ask entry, or a stream route documented as JSON."""
    paths = app_client.app.openapi()["paths"]
    assert paths["/ask"] == ASK_OPENAPI
    assert list(paths[STREAM]["post"]["responses"]["200"]["content"]) == [EVENT_STREAM]
