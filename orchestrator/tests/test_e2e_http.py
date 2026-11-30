"""The three canned flows (rag, sql, anomaly) answered over HTTP by the real app."""

import pytest

from orchestrator.api_contract import AskResponse
from orchestrator.routing import ANOMALY_TIE_FETCH
from orchestrator.tests.conftest import CANNED

MAX_CITATION_CHARS = 500
LATE_PAYMENT_PARAMS = {
    "ticker": "AAPL",
    "start_date": "2023-01-01",
    "end_date": "2023-12-31",
    "min_days_late": 15,
    "limit": 10,
}


def _calls(fake_engines, name):
    return [(args, kwargs) for n, args, kwargs in fake_engines.calls if n == name]


def _check_flow_specifics(name, body, fake_engines):
    if name == "rag":
        assert body.chart is None
        assert _calls(fake_engines, "search") == [((CANNED[name].question, ["AAPL"], 5), {})]
    elif name == "sql":
        assert body.chart is not None
        assert body.chart.chart_type == "bar"
        assert _calls(fake_engines, "run_named") == [(("late_payments", LATE_PAYMENT_PARAMS), {})]
    else:
        assert body.chart is not None
        assert body.chart.chart_type == "table"
        assert _calls(fake_engines, "top_anomalies") == [(("TSLA", ANOMALY_TIE_FETCH), {})]


@pytest.mark.parametrize("name", ["rag", "sql", "anomaly"])
def test_canned_flow_answers_over_http(name, stub_llm, fake_engines, app_client):
    """Catches a flow that skips its engine, cites the wrong ids, or breaks the response shape."""
    flow = CANNED[name]
    stub = stub_llm(list(flow.replies))
    fake_engines.returns.update(flow.returns)

    response = app_client.post("/ask", json={"question": flow.question})

    assert response.status_code == 200
    body = AskResponse.model_validate(response.json())
    assert body.outcome == "answered"
    assert [c.id for c in body.citations] == list(flow.expected_ids)
    assert body.route == list(flow.expected_route)
    assert len(stub.calls) == flow.llm_calls
    assert body.mode == "cloud"
    assert isinstance(response.json()["latency_ms"], int)
    assert body.latency_ms >= 0
    assert all(len(c.text) <= MAX_CITATION_CHARS for c in body.citations)
    assert all(c.source in body.route for c in body.citations)
    assert "[1]" in body.answer
    _check_flow_specifics(name, body, fake_engines)
