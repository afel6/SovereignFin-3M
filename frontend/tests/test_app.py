import ast
import json
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from streamlit.runtime.scriptrunner import get_script_run_ctx
from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parents[1] / "app.py"
UNTRUSTED = (
    "<img src=https://example.invalid/track> **text** <b>bold</b> [link](https://example.com)"
)
# Only catches a hang: a cold interpreter start usually takes a few seconds.
PROCESS_TIMEOUT_SECONDS = 120
# Only catches a hang: one app run usually takes well under a second.
RUN_TIMEOUT_SECONDS = 60
# Loads app.py as a module, as `streamlit run` does, without running main().
LOAD_APP = (
    "import importlib.util, sys; "
    "spec = importlib.util.spec_from_file_location('dashboard', sys.argv[1]); "
    "spec.loader.exec_module(importlib.util.module_from_spec(spec))"
)


@pytest.fixture(autouse=True)
def isolate_app(monkeypatch):
    # AppTest runs no server, so leave Uvicorn logging to the tests that own it.
    monkeypatch.setattr("streamlit.logger.init_uvicorn_logs", lambda: None)
    # The app reads SF_API_BASE; the shell's value must not reach these tests.
    monkeypatch.delenv("SF_API_BASE", raising=False)


def test_app_starts_outside_the_repository_root(tmp_path):
    # `uv run streamlit run frontend/app.py` puts neither the repository root nor the working
    # folder on sys.path; -I and a foreign working folder reproduce that.
    result = subprocess.run(
        [sys.executable, "-I", "-c", LOAD_APP, str(APP)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=PROCESS_TIMEOUT_SECONDS,
        check=False,
    )
    assert "ModuleNotFoundError" not in result.stderr
    assert result.returncode == 0


DARK_SCHEME = "@media (prefers-color-scheme: dark)"
OK_HEALTH = {"status": "ok", "components": dict.fromkeys(("llm", "qdrant", "postgres"), "up")}
DEGRADED_HEALTH = {
    "status": "degraded",
    "components": dict(llm="down", qdrant="up", postgres="up"),
}
MAY_HAVE_CHANGED = "Status may have changed; use Refresh connection"


def test_colours_apply_only_in_the_dark_colour_scheme():
    # Streamlit's theme follows the browser's colour scheme. Dark surfaces under its light
    # theme would sit behind its dark text, so every colour rule lives in the dark block.
    css = APP.with_name("dashboard.css").read_text(encoding="utf-8")
    outside = css
    if (start := css.find(DARK_SCHEME)) >= 0:
        depth = 0
        for end in range(css.index("{", start), len(css)):
            depth += {"{": 1, "}": -1}.get(css[end], 0)
            if depth == 0:
                break
        outside = css[:start] + css[end + 1 :]
    assert not re.search(r"#|rgb|hsl|color|background|border|outline", outside)
    # Streamlit fades captions and the spinner's elapsed time, which leaves them under 4.5:1.
    opaque = {
        selector.strip()
        for selectors in re.findall(r"([^{}]+)\{\s*opacity:\s*1;?\s*\}", outside)
        for selector in re.sub(r"/\*.*?\*/", "", selectors, flags=re.S).split(",")
    }
    assert {'[data-testid="stCaptionContainer"]', '[data-testid="stSpinner"] span'} <= opaque


@pytest.fixture
def api(monkeypatch):
    """The API the app talks to; a test changes its replies through these fields."""
    from frontend import connection

    api = SimpleNamespace(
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
        if in_flight := api.in_flight.get(request.url.path):
            in_flight()
        if request.url.path == "/health":
            api.health_checks += 1
            return httpx.Response(200, json=api.health)
        body = json.loads(request.content)
        api.requests.append(body)
        if body["mode"] == "local":
            return httpx.Response(
                503, json={"detail": "Local mode is not configured on this machine."}
            )
        if api.detail is not None:
            return httpx.Response(503, json={"detail": api.detail})
        return httpx.Response(200, json={**api.reply, "mode": body["mode"]})

    monkeypatch.setattr(
        connection,
        "create_client",
        lambda: create_client(transport=httpx.MockTransport(respond)),
    )
    return api


@pytest.fixture
def dashboard(api):
    return AppTest.from_file(str(APP), default_timeout=RUN_TIMEOUT_SECONDS), api.requests, api.reply


def submit(at, question="Revenue?"):
    at.text_input(key="question").set_value(question)
    next(button for button in at.button if button.label == "Send").click()
    return at.run()


def test_history_modes_health_and_safe_content(dashboard):
    at, requests, _ = dashboard
    at.run()
    assert not at.exception
    assert at.text_input(key="question").label == "Financial question"
    assert at.radio(key="mode").label == "Execution mode"
    assert at.radio(key="mode").value == "Cloud"
    assert {"Status: degraded", "llm: down", "qdrant: up", "postgres: up"} <= {
        item.value for item in at.text
    }

    submit(at, "  Revenue?  ")
    assert requests[0]["question"] == "Revenue?" and requests[0]["mode"] == "cloud"
    assert at.text_input(key="question").value == ""
    values = [item.value for item in at.text]
    assert "rag · ACME · Revenue passage." in values
    assert f"sql · — · {UNTRUSTED}" in values
    assert values.count(UNTRUSTED) == 2
    assert all(UNTRUSTED not in item.value for item in at.markdown)
    assert not at.dataframe and not at.get("vega_lite_chart")
    assert "Mock answer" not in values and not at.info

    at.radio(key="mode").set_value("Local").run()
    assert len(requests) == 1
    submit(at, "Late invoices?")
    assert requests[1]["mode"] == "local"
    assert requests[0]["thread_id"] == requests[1]["thread_id"]
    assert "Local mode is not configured on this machine." in [t.value for t in at.text]
    at.run()
    assert len(requests) == 2 and len(at.chat_message) == 4
    assert not at.exception
    at.button(key="new_conversation").click().run()
    assert not at.chat_message
    at.radio(key="mode").set_value("Cloud").run()
    submit(at)
    assert requests[2]["thread_id"] != requests[0]["thread_id"]


@pytest.mark.parametrize("question", ["", "   ", "x" * 2001])
def test_invalid_input(dashboard, question):
    at, requests, _ = dashboard
    submit(at.run(), question)
    assert not requests
    assert "Enter a question of 1 to 2,000 characters." in [item.value for item in at.error]
    assert not at.exception
    # A refused question stays in the input, so sending again sends it again.
    next(button for button in at.button if button.label == "Send").click().run()
    assert at.text_input(key="question").value == question
    assert not requests


def after_form(at):
    types = [node.type for node in at.main.children.values()]
    return types[types.index("form") + 1 :]


def test_refusal_is_cleared_before_a_question_waits(dashboard, api):
    # Streamlit fades the last run's elements until this run draws over them: the refusal sits
    # in a slot drawn before the question waits, so it never stays under an accepted question.
    at, _, _ = dashboard
    submit(at.run(), "x" * 2001)
    assert after_form(at) == ["error"]
    api.in_flight["/ask"] = stop_this_run
    submit(at)
    assert after_form(at) == ["empty"]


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
            return httpx.Response(
                200,
                json={
                    "status": "ok",
                    "components": dict.fromkeys(("llm", "qdrant", "postgres"), "up"),
                },
            )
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


def test_citation_reference_is_visible_as_plain_text(dashboard):
    at, _, reply = dashboard
    reply["citations"][0]["id"] = UNTRUSTED
    reply["answer"] = "Line one.\n\nLine two."
    submit(at.run())
    assert f"Reference: {UNTRUSTED}" in [item.value for item in at.text]
    assert "Line one.\n\nLine two." in [item.value for item in at.text]
    assert all(UNTRUSTED not in item.value for item in at.markdown)


def sidebar_text(at):
    return [item.value for item in at.sidebar.text]


def refresh(at):
    return next(button for button in at.button if button.label == "Refresh connection").click()


@pytest.mark.parametrize(
    ("outcome", "words"),
    [
        ("answered", "Answered"),
        ("not_found", "Not found"),
        ("refused", "Refused"),
        ("clarify", "Needs clarification"),
    ],
)
def test_outcome_words(dashboard, outcome, words):
    at, _, reply = dashboard
    reply["outcome"] = outcome
    if outcome != "answered":
        reply["citations"] = []
    assert words in [item.value for item in submit(at.run()).text]


def test_unavailable_detail_is_plain_text(dashboard, api):
    at, _, _ = dashboard
    api.detail = UNTRUSTED
    submit(at.run())
    assert not at.exception
    assert UNTRUSTED in [item.value for item in at.text]
    assert all(UNTRUSTED not in item.value for item in [*at.markdown, *at.error])


def test_history_keeps_the_latest_50_questions(dashboard):
    at, requests, _ = dashboard
    at.run()
    for number in range(51):
        submit(at, f"Question {number}")
    questions = [message.text[0].value for message in at.chat_message if message.name == "user"]
    assert questions == [f"Question {number}" for number in range(1, 51)]
    assert len(requests) == 51
    assert "Showing the latest 50 questions in this session." in [item.value for item in at.caption]


def test_refresh_connection_reads_health_again(dashboard, api):
    at, _, _ = dashboard
    at.run()
    api.health = OK_HEALTH
    at.run()
    assert "Status: degraded" in sidebar_text(at) and api.health_checks == 1
    refresh(at).run()
    assert {"Status: ok", "llm: up", "qdrant: up", "postgres: up"} <= set(sidebar_text(at))
    assert api.health_checks == 2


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


INTERRUPTED = "This question was interrupted. Ask it again."


def chat_text(at):
    return [item.value for message in at.chat_message for item in message.text]


def stop_this_run():
    # What a widget event does to a run that waits on the API: Streamlit stops it and
    # starts a new run at once.
    get_script_run_ctx().script_requests.request_stop()


def test_question_interrupted_while_waiting_is_kept(dashboard, api):
    at, requests, _ = dashboard
    api.in_flight["/ask"] = stop_this_run
    submit(at.run(), "Revenue?")
    assert chat_text(at) == ["Revenue?"]  # shown while it waits
    api.in_flight.clear()
    at.run()
    assert chat_text(at) == ["Revenue?", INTERRUPTED]
    assert len(requests) == 1
    submit(at, "Late invoices?")
    assert chat_text(at)[:2] == ["Revenue?", INTERRUPTED]
    assert chat_text(at)[2] == "Late invoices?" and len(requests) == 2


@pytest.mark.parametrize("question", ["\x1c", "\x1cq\x1c"])
def test_question_is_checked_by_the_contract_model(dashboard, question):
    # The contract model strips whitespace but keeps \x1c-\x1f, which str.strip removes.
    at, requests, _ = dashboard
    submit(at.run(), question)
    assert [request["question"] for request in requests] == [question]


def test_error_reply_is_one_plain_line(dashboard, api):
    at, _, _ = dashboard
    api.detail = "LLM unavailable"
    submit(at.run())
    assistant = at.chat_message[1]
    assert [item.value for item in assistant.text] == ["LLM unavailable"]
    assert not assistant.markdown


def test_page_is_drawn_before_the_health_check(dashboard, api):
    # A run stopped while /health waits shows what was drawn before the check.
    at, _, _ = dashboard
    api.in_flight["/health"] = stop_this_run
    at.run()
    assert [item.value for item in at.title] == ["Financial intelligence"]
    assert at.text_input(key="question").label == "Financial question"


def test_health_stays_drawn_while_a_question_waits(dashboard, api):
    # A run stopped while /ask waits shows what was drawn before the call.
    at, _, _ = dashboard
    at.run()
    api.in_flight["/ask"] = stop_this_run
    submit(at)
    assert {"Status: degraded", "llm: down"} <= set(sidebar_text(at))
    assert api.health_checks == 1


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
    ],
)
def test_health_panel_notes_a_status_that_may_have_changed(
    dashboard, api, mode, health, detail, may_have_changed
):
    at, _, _ = dashboard
    api.health = health
    api.detail = detail
    at.run().radio(key="mode").set_value(mode)
    submit(at)
    assert (MAY_HAVE_CHANGED in sidebar_text(at)) is may_have_changed
    refresh(at).run()
    assert MAY_HAVE_CHANGED not in sidebar_text(at)
    assert api.health_checks == 2


def test_every_dashboard_function_states_its_return_type():
    for module in APP.parent.glob("*.py"):
        tree = ast.parse(module.read_text(encoding="utf-8"))
        functions = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)]
        assert [node.name for node in functions if node.returns is None] == [], module.name
