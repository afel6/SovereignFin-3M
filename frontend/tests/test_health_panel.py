"""Health panel tests: what the sidebar shows about the API connection, and when it checks."""

import httpx
import pytest
from streamlit.testing.v1 import AppTest

from frontend.tests.conftest import (
    APP,
    DEGRADED_HEALTH,
    RUN_TIMEOUT_SECONDS,
    chat_text,
    refresh,
    sidebar_text,
    stop_this_run,
    submit,
)

OK_HEALTH = {"status": "ok", "components": dict.fromkeys(("llm", "qdrant", "postgres"), "up")}
MAY_HAVE_CHANGED = "Status may have changed; use Refresh connection"


def test_invalid_api_configuration_is_safe(monkeypatch):
    monkeypatch.setenv("SF_API_BASE", "http://localhost:not-a-port")
    at = submit(AppTest.from_file(str(APP), default_timeout=RUN_TIMEOUT_SECONDS).run())
    assert not at.exception
    values = [item.value for item in at.text]
    assert "Status: unavailable" in values
    assert "The API address is invalid." in values
    assert all("not-a-port" not in value for value in values)


def test_connection_loss_and_recovery(monkeypatch):
    from frontend import connection

    connected = True
    health_checks = 0
    create_client = connection.create_client

    def respond(request):
        nonlocal health_checks
        if request.url.path == "/health":
            health_checks += 1
        if not connected:
            raise httpx.ConnectError("internal network details", request=request)
        if request.url.path == "/health":
            return httpx.Response(200, json=OK_HEALTH)
        return httpx.Response(
            200,
            json=dict(
                answer="Recovered",
                outcome="not_found",
                citations=[],
                warnings=[],
                chart=None,
                mode="cloud",
                route=[],
                latency_ms=0,
            ),
        )

    monkeypatch.setattr(
        connection, "create_client", lambda: create_client(transport=httpx.MockTransport(respond))
    )
    at = AppTest.from_file(str(APP), default_timeout=RUN_TIMEOUT_SECONDS).run()
    connected = False
    submit(at)
    assert "Status: disconnected" in [item.value for item in at.text]
    assert health_checks == 1
    connected = True
    submit(at)
    assert {"Status: ok", "Recovered"} <= {item.value for item in at.text}
    assert health_checks == 2
    at.run()
    assert health_checks == 2


def test_answer_after_a_failed_check_is_drawn_before_the_next_check(dashboard, fake_api):
    # A good reply after a failed check drops that check: the next run draws the answer,
    # then checks the API.
    at, _, reply = dashboard
    reply["answer"] = "Answer after the API came back."
    fake_api.health = {}  # a reply the app cannot read
    at.run()
    assert "Status: unavailable" in sidebar_text(at)
    fake_api.health = OK_HEALTH
    fake_api.in_flight["/health"] = stop_this_run
    submit(at)
    assert "Answer after the API came back." in chat_text(at)
    assert sidebar_text(at) == []


def test_refresh_connection_reads_health_again(dashboard, fake_api):
    at, _, _ = dashboard
    at.run()
    fake_api.health = OK_HEALTH
    at.run()
    assert "Status: degraded" in sidebar_text(at) and fake_api.health_checks == 1
    refresh(at).run()
    assert {"Status: ok", "llm: up", "qdrant: up", "postgres: up"} <= set(sidebar_text(at))
    assert fake_api.health_checks == 2


def health_slots(at):
    panel = list(at.sidebar.children.values())[-1]
    return [
        [line.value for line in getattr(slot, "children", {}).values()]
        for slot in panel.children.values()
    ]


def test_health_panel_is_replaced_as_one_slot(dashboard):
    # Streamlit fades old lines until a run draws over each of them; one slot is replaced
    # whole, so a slow check leaves no old line on screen.
    at, _, _ = dashboard
    lines = ["API connection", "Status: degraded", "llm: down", "qdrant: up", "postgres: up"]
    assert health_slots(at.run()) == [lines]  # checked in this run
    assert health_slots(at.run()) == [lines]  # drawn from the stored check
    assert health_slots(refresh(at).run()) == [lines]


@pytest.mark.parametrize("refreshed", [False, True], ids=["first_run", "refresh"])
def test_page_is_drawn_before_the_health_check(dashboard, fake_api, refreshed):
    # A run stopped while /health waits shows what was drawn before the check, and no line
    # of an earlier check.
    at, _, _ = dashboard
    if refreshed:
        at.run()
    fake_api.in_flight["/health"] = stop_this_run
    (refresh(at) if refreshed else at).run()
    assert [item.value for item in at.title] == ["Financial intelligence"]
    assert at.text_input(key="question").label == "Financial question"
    assert sidebar_text(at) == []


def test_health_stays_drawn_while_a_question_waits(dashboard, fake_api):
    # A run stopped while /ask waits shows what was drawn before the call.
    at, _, _ = dashboard
    at.run()
    fake_api.in_flight["/ask"] = stop_this_run
    submit(at)
    assert {"Status: degraded", "llm: down"} <= set(sidebar_text(at))
    assert fake_api.health_checks == 1


@pytest.mark.parametrize(
    ("mode", "health", "detail", "may_have_changed"),
    [
        ("Cloud", OK_HEALTH, "Qdrant unavailable", True),
        # /health reports llm down while Cloud mode is not configured.
        ("Cloud", OK_HEALTH, "Cloud mode is not configured: set NVIDIA_API_KEY.", True),
        ("Cloud", DEGRADED_HEALTH, None, True),
        ("Cloud", OK_HEALTH, None, False),
        # Local mode's "not configured" reply says nothing about llm, qdrant or postgres.
        ("Local", OK_HEALTH, None, False),
        # A failed reply is no answer, so it says nothing against a degraded panel.
        ("Local", DEGRADED_HEALTH, None, False),
    ],
)
def test_health_panel_notes_a_status_that_may_have_changed(
    dashboard, fake_api, mode, health, detail, may_have_changed
):
    at, _, _ = dashboard
    fake_api.health = health
    fake_api.detail = detail
    at.run().radio(key="mode").set_value(mode)
    submit(at)
    assert (MAY_HAVE_CHANGED in sidebar_text(at)) is may_have_changed
    refresh(at).run()
    assert MAY_HAVE_CHANGED not in sidebar_text(at)
    assert fake_api.health_checks == 2
