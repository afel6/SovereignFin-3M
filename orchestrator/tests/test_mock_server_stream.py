"""The mock's POST /ask/stream: its canned trace step by step with a short pause, then the canned
answer; mode "local" ends with the error event; the same 413 and 422 replies before any stream."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from orchestrator import mock_server
from orchestrator.tests.backend_fakes import (
    DETAIL_CASES,
    JSON_HEADERS,
    MAX_BODY,
    assert_too_large,
    padded_body,
    two_chunks,
)
from orchestrator.tests.test_ask_stream import STREAM, events_of, expected_events

client = TestClient(mock_server.app)
LOCAL_DETAIL = {"detail": "Local mode is not configured on this machine."}
QUESTIONS = ["What was Apple's revenue?", "Who pays late?", "Any anomalies?", "Tell me a joke"]


@pytest.fixture(autouse=True)
def pauses(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """The mock's pauses, recorded instead of slept."""
    seen: list[float] = []

    async def pause(seconds: float) -> None:
        seen.append(seconds)

    monkeypatch.setattr(mock_server, "asyncio", SimpleNamespace(sleep=pause))
    return seen


@pytest.mark.parametrize("question", QUESTIONS)
def test_stream_sends_the_canned_trace_then_the_ask_answer(question, pauses):
    """Fails a mock stream whose steps, times or answer differ from its /ask reply, or that sends
    every step at once with no pause."""
    asked = client.post("/ask", json={"question": question})
    events = events_of(client.post(STREAM, json={"question": question}))
    assert events[-1][0] == "answer"
    assert {**events[-1][1], "latency_ms": 0} == {**asked.json(), "latency_ms": 0}
    assert events == expected_events(events[-1][1])
    ran = [item for item in asked.json()["trace"] if item["status"] != "skipped"]
    assert mock_server.STREAM_STEP_DELAY_S > 0
    assert pauses == [mock_server.STREAM_STEP_DELAY_S] * len(ran)


def test_local_mode_ends_with_the_ask_error_event():
    """Fails a mock stream that answers mode "local" or words its error unlike /ask."""
    body = {"question": "revenue", "mode": "local"}
    asked = client.post("/ask", json=body)
    assert (asked.status_code, asked.json()) == (503, LOCAL_DETAIL)
    assert events_of(client.post(STREAM, json=body)) == [("error", LOCAL_DETAIL)]


def test_body_over_the_cap_is_413_before_any_stream():
    """Fails a mock stream route outside the body cap."""
    assert_too_large(client.post(STREAM, content=padded_body(MAX_BODY + 1), headers=JSON_HEADERS))
    body = two_chunks(padded_body(MAX_BODY + 1))
    assert_too_large(client.post(STREAM, content=body, headers=JSON_HEADERS))


@pytest.mark.parametrize(("body", "expected"), DETAIL_CASES)
def test_invalid_body_is_422_before_any_stream(body, expected):
    """Fails a mock stream route that streams a body the mock's /ask refuses."""
    reply = client.post(STREAM, json=body)
    assert (reply.status_code, reply.json()) == (422, {"detail": expected})
