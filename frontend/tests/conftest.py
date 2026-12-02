"""Shared stand-ins for the dashboard tests: a fake API and helpers that drive the page."""

import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from streamlit.dataframe_util import convert_arrow_bytes_to_pandas_df
from streamlit.runtime.scriptrunner import get_script_run_ctx
from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parents[1] / "app.py"
UNTRUSTED = (
    "<img src=https://example.invalid/track> **text** <b>bold</b> [link](https://example.com)"
)
# Only catches a hang: one app run usually takes well under a second.
RUN_TIMEOUT_SECONDS = 60
DEGRADED_HEALTH = {
    "status": "degraded",
    "components": dict(llm="down", qdrant="up", postgres="up"),
}


@pytest.fixture(autouse=True)
def isolate_app(monkeypatch):
    # AppTest runs no server, so leave Uvicorn logging to the tests that own it.
    monkeypatch.setattr("streamlit.logger.init_uvicorn_logs", lambda: None)
    # The app reads SF_API_BASE; the shell's value must not reach these tests.
    monkeypatch.delenv("SF_API_BASE", raising=False)


@pytest.fixture
def fake_api(monkeypatch):
    """The API the app talks to; a test changes its replies through these fields."""
    from frontend import connection

    fake = SimpleNamespace(
        requests=[],
        health_checks=0,
        health=DEGRADED_HEALTH,
        reply=dict(
            answer=UNTRUSTED,
            outcome="answered",
            warnings=[UNTRUSTED],
            route=["rag"],
            latency_ms=12,
            chart=None,
            citations=[
                dict(id="1", source="rag", ticker="ACME", text="Revenue passage."),
                dict(id="2", source="sql", ticker=None, text=UNTRUSTED),
            ],
        ),
        detail=None,  # when set, a Cloud /ask gets a 503 with this detail
        in_flight={},  # path -> function called while that request waits for its reply
    )
    create_client = connection.create_client

    def respond(request):
        if in_flight := fake.in_flight.get(request.url.path):
            in_flight()
        if request.url.path == "/health":
            fake.health_checks += 1
            return httpx.Response(200, json=fake.health)
        body = json.loads(request.content)
        fake.requests.append(body)
        if body["mode"] == "local":
            return httpx.Response(
                503, json={"detail": "Local mode is not configured on this machine."}
            )
        if fake.detail is not None:
            return httpx.Response(503, json={"detail": fake.detail})
        return httpx.Response(200, json={**fake.reply, "mode": body["mode"]})

    monkeypatch.setattr(
        connection,
        "create_client",
        lambda: create_client(transport=httpx.MockTransport(respond)),
    )
    return fake


@pytest.fixture
def dashboard(fake_api):
    return (
        AppTest.from_file(str(APP), default_timeout=RUN_TIMEOUT_SECONDS),
        fake_api.requests,
        fake_api.reply,
    )


def submit(at, question="Revenue?"):
    at.text_input(key="question").set_value(question)
    next(button for button in at.button if button.label == "Send").click()
    return at.run()


def refresh(at):
    return next(button for button in at.button if button.label == "Refresh connection").click()


def sidebar_text(at):
    return [item.value for item in at.sidebar.text]


def chat_text(at):
    return [item.value for message in at.chat_message for item in message.text]


def stop_this_run():
    # What a widget event does to a run that waits on the API: Streamlit stops it and
    # starts a new run at once.
    get_script_run_ctx().script_requests.request_stop()


def chart_views(at):
    """Each chart's Vega-Lite spec with the rows it plots, in page order."""
    views = []
    for chart in at.get("vega_lite_chart"):
        # Streamlit sends the plotted rows as Arrow: a named dataset, or unnamed data.
        tables = [dataset.data.data for dataset in chart.proto.datasets] or [chart.proto.data.data]
        rows = [
            row
            for table in tables
            for row in convert_arrow_bytes_to_pandas_df(table).to_dict("records")
        ]
        views.append((json.loads(chart.proto.spec), rows))
    return views


def luminance(colour):
    """Relative luminance of a #rrggbb colour (WCAG 2)."""
    channels = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(first, second):
    high, low = sorted((luminance(first), luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)
