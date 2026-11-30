import json
from http import HTTPStatus

import httpx
import pytest
from fastapi.testclient import TestClient

from frontend import connection
from orchestrator.mock_server import app


@pytest.fixture(autouse=True)
def no_api_base(monkeypatch):
    monkeypatch.delenv("SF_API_BASE", raising=False)


@pytest.fixture
def api():
    from frontend import api_client

    return api_client


def test_configuration(monkeypatch):
    with connection.create_client() as client:
        assert str(client.base_url) == "http://127.0.0.1:8000"
        assert client.timeout == httpx.Timeout(100)
        assert client.trust_env is False
        assert client.follow_redirects is False
        assert connection.TIMEOUT_SECONDS == 100
    monkeypatch.setenv("SF_API_BASE", "")
    with connection.create_client() as client:
        assert str(client.base_url) == "http://127.0.0.1:8000"
    monkeypatch.setenv("SF_API_BASE", "http://localhost:9000")
    with connection.create_client() as client:
        assert str(client.base_url) == "http://localhost:9000"


@pytest.mark.parametrize("base", ["http://host:8000/api", "http://host:8000/api/"])
def test_api_base_path_prefix_kept(api, monkeypatch, base):
    sent = []

    def respond(request):
        sent.append((request.method, str(request.url)))
        return httpx.Response(HTTPStatus.SERVICE_UNAVAILABLE, json={"detail": "LLM unavailable"})

    monkeypatch.setenv("SF_API_BASE", base)
    with connection.create_client(transport=httpx.MockTransport(respond)) as client:
        api.ask(client, "q", "cloud")
        api.health(client)
    assert sent == [("POST", "http://host:8000/api/ask"), ("GET", "http://host:8000/api/health")]


def test_mock_contract(api, monkeypatch):
    monkeypatch.setenv("SF_LLM_PROVIDER", "stub")
    with TestClient(app) as client:
        revenue = api.ask(client, "What was revenue in 2023?", "cloud")
        late = api.ask(client, "Which invoices are late?", "cloud")
        anomaly = api.ask(client, "Any anomalies?", "cloud")
        local = api.ask(client, "What was revenue?", "local")
        health = api.health(client)

    assert revenue.outcome == "answered" and revenue.citations and "rag" in revenue.route
    assert late.chart.chart_type == "bar" and "sql" in late.route
    assert anomaly.chart.chart_type == "table" and "anomaly" in anomaly.route
    assert local.status_code == HTTPStatus.SERVICE_UNAVAILABLE
    assert local.message == "Local mode is not configured on this machine."
    assert health.status == "ok"
    assert health.components.model_dump() == dict(llm="up", qdrant="up", postgres="up")


def test_health_has_its_own_short_timeout(api):
    # A hung API must not hold the health panel for the whole /ask timeout.
    timeouts = {}

    def respond(request):
        timeouts[request.url.path] = request.extensions["timeout"]["read"]
        return httpx.Response(HTTPStatus.SERVICE_UNAVAILABLE, json={"detail": "LLM unavailable"})

    with connection.create_client(transport=httpx.MockTransport(respond)) as client:
        api.health(client)
        api.ask(client, "q", "cloud")
    assert timeouts["/health"] < timeouts["/ask"] == connection.TIMEOUT_SECONDS
    assert timeouts["/health"] == api.HEALTH_TIMEOUT_SECONDS


@pytest.mark.parametrize("thread_id", ["t-1", None])
def test_request_body(api, thread_id):
    def respond(request):
        assert request.method == "POST" and request.url.path == "/ask"
        assert request.extensions["timeout"]["read"] == 100
        body = json.loads(request.content)
        assert body.pop("thread_id", None) == thread_id
        assert body == {"question": "q", "mode": "local"}
        return httpx.Response(HTTPStatus.SERVICE_UNAVAILABLE, json={"detail": "LLM unavailable"})

    with connection.create_client(transport=httpx.MockTransport(respond)) as client:
        error = api.ask(client, "  q  ", "local", thread_id)
    assert error.message == "LLM unavailable"


@pytest.mark.parametrize(
    ("failure", "message", "status"),
    [
        (httpx.ConnectError, "Cannot reach the API.", None),
        (httpx.RemoteProtocolError, "Cannot reach the API.", None),
        (httpx.ReadError, "Cannot reach the API.", None),
        (httpx.ReadTimeout, "The API request timed out.", None),
        (
            HTTPStatus.UNPROCESSABLE_ENTITY,
            "The API rejected the request.",
            HTTPStatus.UNPROCESSABLE_ENTITY,
        ),
        (HTTPStatus.SERVICE_UNAVAILABLE, "The API is unavailable.", HTTPStatus.SERVICE_UNAVAILABLE),
        (
            HTTPStatus.INTERNAL_SERVER_ERROR,
            "The API returned an unexpected HTTP response.",
            HTTPStatus.INTERNAL_SERVER_ERROR,
        ),
        (HTTPStatus.OK, "The API returned an invalid response.", HTTPStatus.OK),
        ("json", "The API returned an invalid response.", HTTPStatus.OK),
    ],
)
def test_error_mapping(api, failure, message, status):
    def respond(request):
        if isinstance(failure, type):
            raise failure("Untrusted transport details", request=request)
        if failure == "json":
            return httpx.Response(HTTPStatus.OK, text="<html>")
        return httpx.Response(failure, json={"detail": ["untrusted validation details"]})

    with connection.create_client(transport=httpx.MockTransport(respond)) as client:
        for result in (api.ask(client, "q", "cloud"), api.health(client)):
            assert result == api.ApiError(message, status, transport_error=status is None)


def refuse_request(request):
    pytest.fail(f"Unexpected request: {request.url.path}")


@pytest.mark.parametrize("question", ["   ", "a" * 2001])
def test_invalid_question_never_sent(api, question):
    with connection.create_client(transport=httpx.MockTransport(refuse_request)) as client:
        result = api.ask(client, question, "cloud")
    assert result.message == "Enter a question of 1 to 2,000 characters."


@pytest.mark.parametrize(
    "base",
    [
        "ftp://localhost",
        "http://",
        "http://localhost:abc",
        "http://localhost?",
        "http://name:password@localhost",
        "https://localhost?token=value",
        "https://localhost#fragment",
    ],
)
def test_invalid_api_base_rejected(monkeypatch, base):
    monkeypatch.setenv("SF_API_BASE", base)
    with pytest.raises(connection.ApiConfigurationError, match=r"^The API address is invalid\.$"):
        connection.create_client()


@pytest.mark.parametrize("field", ["chart", "warnings", "citations"])
def test_missing_nullable_or_list_fields_are_invalid(api, field):
    payload = dict(
        answer="Sample",
        outcome="not_found",
        citations=[],
        chart=None,
        route=[],
        latency_ms=1,
        mode="cloud",
        warnings=[],
    )
    payload.pop(field)
    with connection.create_client(
        transport=httpx.MockTransport(lambda request: httpx.Response(HTTPStatus.OK, json=payload))
    ) as client:
        assert (
            api.ask(client, "Question?", "cloud").message == "The API returned an invalid response."
        )


@pytest.mark.parametrize("thread_id", ["bad id", "a" * 65])
def test_invalid_thread_id_never_sent(api, thread_id):
    with connection.create_client(transport=httpx.MockTransport(refuse_request)) as client:
        assert api.ask(client, "Question?", "cloud", thread_id) == api.ApiError(
            "The question settings are invalid."
        )


def test_invalid_mode_never_sent(api):
    with connection.create_client(transport=httpx.MockTransport(refuse_request)) as client:
        assert api.ask(client, "Question?", "LOCAL", "t-1") == api.ApiError(
            "The question settings are invalid."
        )
        assert api.ask(client, "   ", "LOCAL") == api.ApiError(
            "Enter a question of 1 to 2,000 characters."
        )


@pytest.mark.parametrize("detail", ["", "  "])
def test_unavailable_with_empty_detail(api, detail):
    def respond(request):
        return httpx.Response(HTTPStatus.SERVICE_UNAVAILABLE, json={"detail": detail})

    with connection.create_client(transport=httpx.MockTransport(respond)) as client:
        assert api.ask(client, "Question?", "cloud") == api.ApiError(
            "The API is unavailable.", HTTPStatus.SERVICE_UNAVAILABLE
        )


def test_unavailable_with_non_json_detail(api):
    def respond(request):
        return httpx.Response(HTTPStatus.SERVICE_UNAVAILABLE, text="<html>Unavailable</html>")

    with connection.create_client(transport=httpx.MockTransport(respond)) as client:
        assert api.ask(client, "Question?", "cloud") == api.ApiError(
            "The API is unavailable.", HTTPStatus.SERVICE_UNAVAILABLE
        )
