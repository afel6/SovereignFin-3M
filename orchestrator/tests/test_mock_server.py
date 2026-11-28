"""Tests for the mock HTTP server (orchestrator/mock_server.py)."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from orchestrator.api_contract import TRACE_ORDER, AskResponse, HealthResponse
from orchestrator.mock_server import KEYWORDS, app
from orchestrator.tests.backend_fakes import (
    CHUNK_BYTES,
    DETAIL_CASES,
    ECHO_CASES,
    JSON_HEADERS,
    JSON_INVALID_REPLY,
    LONE_SURROGATE_BODIES,
    MAX_BODY,
    UI_ORIGIN,
    UNPARSABLE_BODIES,
    assert_too_large,
    padded_body,
    post_padded,
    run_raw,
    two_chunks,
)

client = TestClient(app)

LOCAL_DETAIL = {"detail": "Local mode is not configured on this machine."}
ALLOWED_ORIGINS = ["http://localhost:5173", "http://localhost:8501"]
DENIED_ORIGINS = ["http://localhost:3000", "http://127.0.0.1:5173"]
ACAO = "access-control-allow-origin"


def ask(question, **extra):
    return client.post("/ask", json={"question": question, **extra})


def ask_ok(question, **extra) -> AskResponse:
    response = ask(question, **extra)
    assert response.status_code == 200
    return AskResponse.model_validate(response.json())


def test_revenue_question_is_answered_by_rag():
    """Fails if the revenue keyword does not give a cited rag answer in cloud mode."""
    body = ask_ok("What was ACME revenue last year?")
    assert body.route == ["rag"]
    assert body.outcome == "answered"
    assert body.citations
    assert all(c.source == "rag" for c in body.citations)
    assert body.mode == "cloud"
    assert isinstance(body.latency_ms, int) and body.latency_ms >= 0


def test_late_question_routes_to_sql_with_bar_chart():
    """Fails if 'late' does not give route sql with a bar chart."""
    body = ask_ok("Which vendors were paid late?")
    assert body.route == ["sql"]
    assert body.chart is not None and body.chart.chart_type == "bar"


@pytest.mark.parametrize("question", ["Show anomalies for ACME", "anomalous payments"])
def test_anomaly_question_routes_to_anomaly_with_table(question):
    """Fails if the 'anomal' stem does not give route anomaly with a table chart."""
    body = ask_ok(question)
    assert body.route == ["anomaly"]
    assert body.chart is not None and body.chart.chart_type == "table"


@pytest.mark.parametrize(
    ("question", "route"),
    [
        ("REVENUE growth", ["rag"]),
        ("late revenue", ["rag"]),
        ("late anomalies", ["sql"]),
    ],
)
def test_keyword_matching_is_casefolded_and_ordered(question, route):
    """Fails if matching is case-sensitive or the order is not revenue, late, anomal."""
    assert ask_ok(question).route == route


def test_unknown_question_is_not_found():
    """Fails if a question without keyword gets an answer, citations or a chart."""
    body = ask_ok("Tell me a joke")
    assert body.outcome == "not_found"
    assert body.route == []
    assert body.citations == []
    assert body.chart is None


@pytest.mark.parametrize("question", ["What was ACME revenue?", "Tell me a joke"])
def test_local_mode_is_503_before_keywords(question):
    """Fails if local mode is answered, or if the keyword check runs before the mode check."""
    response = ask(question, mode="local")
    assert response.status_code == 503
    assert response.json() == LOCAL_DETAIL


def test_explicit_cloud_mode_is_echoed():
    """Fails if the response mode is not taken from the request."""
    assert ask_ok("revenue", mode="cloud").mode == "cloud"


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"question": ""},
        {"question": "   "},
        {"question": "x" * 2001},
        {"question": 123},
        {"question": "revenue", "mode": "remote"},
        {"question": "revenue", "thread_id": "a/b"},
        {"question": "revenue", "thread_id": "a" * 65},
    ],
)
def test_invalid_body_is_422(payload):
    """Fails if an invalid body is accepted or its 422 list keeps input or ctx."""
    response = client.post("/ask", json=payload)
    assert response.status_code == 422
    for item in response.json()["detail"]:
        assert "input" not in item and "ctx" not in item


def test_non_json_body_is_422():
    """Fails if a body that is not JSON gives anything but the 422 json_invalid reply."""
    response = client.post("/ask", content="not json", headers={"content-type": "application/json"})
    assert response.status_code == 422
    assert response.json() == JSON_INVALID_REPLY


@pytest.mark.parametrize(
    "payload",
    [{"question": "x" * 2000}, {"question": "revenue", "thread_id": "a" * 64}],
)
def test_boundary_values_are_accepted(payload):
    """Fails if a value at the documented limit is refused."""
    assert client.post("/ask", json=payload).status_code == 200


def test_health_reports_all_components_up():
    """Fails if /health is not ok with llm, qdrant and postgres up."""
    response = client.get("/health")
    assert response.status_code == 200
    body = HealthResponse.model_validate(response.json())
    assert body.status == "ok"
    assert body.components.model_dump() == {"llm": "up", "qdrant": "up", "postgres": "up"}


def test_ask_response_is_json():
    """Fails if the content type of a 200 reply is not application/json."""
    response = ask("revenue")
    assert response.headers["content-type"].split(";")[0] == "application/json"


@pytest.mark.parametrize("origin", ALLOWED_ORIGINS)
def test_preflight_allows_listed_origin(origin):
    """Fails if a listed origin is not echoed on the preflight."""
    response = client.options(
        "/ask",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert response.status_code == 200
    assert response.headers[ACAO] == origin


@pytest.mark.parametrize("origin", DENIED_ORIGINS)
def test_preflight_denies_other_origin(origin):
    """Fails if CORS is open to an origin outside the two listed ones."""
    response = client.options(
        "/ask",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert ACAO not in response.headers


@pytest.mark.parametrize("origin", ALLOWED_ORIGINS)
def test_actual_requests_carry_cors_header_for_listed_origin(origin):
    """Fails if POST /ask or GET /health lack the echoed origin."""
    headers = {"Origin": origin}
    assert (
        client.post("/ask", json={"question": "revenue"}, headers=headers).headers[ACAO] == origin
    )
    assert client.get("/health", headers=headers).headers[ACAO] == origin


@pytest.mark.parametrize("origin", DENIED_ORIGINS)
def test_actual_requests_have_no_cors_header_for_other_origin(origin):
    """Fails if POST /ask or GET /health carry the header for a disallowed origin."""
    headers = {"Origin": origin}
    assert ACAO not in client.post("/ask", json={"question": "revenue"}, headers=headers).headers
    assert ACAO not in client.get("/health", headers=headers).headers


def test_body_over_the_cap_is_413_by_content_length():
    """Fails a mock that has no body cap or words the 413 differently."""
    assert_too_large(post_padded(client, MAX_BODY + 1))


def test_body_at_the_cap_is_accepted():
    """Fails a mock whose cap is off by one and rejects exactly 32 KiB."""
    assert post_padded(client, MAX_BODY).status_code == 200


def test_chunked_body_over_the_cap_is_413():
    """Fails a mock that checks only Content-Length and lets a chunked body through."""
    reply = client.post("/ask", content=two_chunks(padded_body(MAX_BODY + 1)), headers=JSON_HEADERS)
    assert "content-length" not in reply.request.headers
    assert_too_large(reply)


def test_chunked_body_at_the_cap_is_accepted():
    """Fails a mock that counts chunked bytes wrongly and rejects exactly 32 KiB."""
    reply = client.post("/ask", content=two_chunks(padded_body(MAX_BODY)), headers=JSON_HEADERS)
    assert "content-length" not in reply.request.headers
    assert reply.status_code == 200


def test_413_carries_the_cors_header_for_the_ui_origin():
    """Fails a mock whose body cap sits outside the CORS layer so the UI cannot read the 413."""
    reply = post_padded(client, MAX_BODY + 1, headers={"Origin": UI_ORIGIN})
    assert reply.status_code == 413
    assert reply.headers[ACAO] == UI_ORIGIN


def test_declared_oversize_length_never_reads_the_body():
    """Fails a mock that reads the body before checking the declared Content-Length."""
    assert run_raw(app, [(b"content-length", b"1000000000")], max_calls=1000) == (413, 0)


def test_chunked_body_is_not_read_past_the_cap():
    """Fails a mock that reads the whole chunked body before answering 413."""
    result = run_raw(app, [(b"transfer-encoding", b"chunked")], max_calls=1000)
    assert result == (413, MAX_BODY // CHUNK_BYTES + 1)


@pytest.mark.parametrize("raw", LONE_SURROGATE_BODIES)
def test_lone_surrogate_is_422_not_500(raw):
    """Fails a mock that crashes or leaks input or ctx when an error holds a lone surrogate."""
    reply = client.post("/ask", content=raw, headers=JSON_HEADERS)
    assert reply.status_code == 422
    assert reply.headers["content-type"] == "application/json"
    detail = reply.json()["detail"]
    assert isinstance(detail, list) and detail
    for item in detail:
        assert {"type", "loc", "msg"} <= item.keys()
        assert "input" not in item and "ctx" not in item


@pytest.mark.parametrize("raw", UNPARSABLE_BODIES)
def test_unparsable_body_is_422_json_invalid(raw):
    """Fails a mock that answers an unparsable body with 400 or 500, not 422 json_invalid."""
    assert len(raw) <= MAX_BODY
    reply = client.post("/ask", content=raw, headers=JSON_HEADERS)
    assert reply.status_code == 422, (reply.status_code, reply.text)
    assert reply.json() == JSON_INVALID_REPLY


@pytest.mark.parametrize(("raw", "marker"), ECHO_CASES)
def test_422_never_echoes_input_or_ctx(raw, marker):
    """Fails a mock that returns the rejected input or the error context in the 422."""
    reply = client.post("/ask", content=raw, headers=JSON_HEADERS)
    assert reply.status_code == 422
    for item in reply.json()["detail"]:
        assert {"type", "loc", "msg"} <= item.keys()
        assert "input" not in item and "ctx" not in item
    assert marker not in reply.text


@pytest.mark.parametrize(("body", "expected"), DETAIL_CASES)
def test_422_detail_is_the_error_list_without_input_and_ctx(body, expected):
    """Fails a mock that drops type, loc or msg, or keeps input or ctx, in the 422 list."""
    reply = client.post("/ask", json=body)
    assert reply.status_code == 422
    assert reply.json() == {"detail": expected}


FIXTURE = Path(__file__).parents[1] / "fixtures" / "mock_responses.json"
TOOL_STEPS = ("rag", "sql", "anomaly", "kg")
TRACE_QUESTIONS = ["revenue", "late", "anomal", "Tell me a joke"]


@pytest.mark.parametrize("question", TRACE_QUESTIONS)
def test_canned_trace_follows_the_route_and_outcome(question):
    """Fails if a canned trace misorders steps or marks tools, check or chart wrongly."""
    body = ask_ok(question)
    assert [t.step for t in body.trace] == list(TRACE_ORDER)
    for item in body.trace:
        ran = item.step in ("plan", "write")
        ran = ran or (item.step in TOOL_STEPS and item.step in body.route)
        ran = ran or (item.step in ("check", "chart") and body.outcome == "answered")
        assert item.status == ("ok" if ran else "skipped")
        assert (item.ms > 0) if ran else (item.ms == 0)


@pytest.mark.parametrize(
    ("question", "key"), list(zip(TRACE_QUESTIONS, [*KEYWORDS, "no_match"], strict=True))
)
def test_trace_is_the_only_change_to_the_fixture_reply(question, key):
    """Fails if adding the trace altered any other field of a canned reply."""
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))[key]
    reply = ask(question).json()
    reply.pop("trace")
    for field in ("mode", "latency_ms"):
        reply.pop(field)
        fixture.pop(field, None)
    assert reply == fixture
