"""Page tests for the fallback dashboard: health, answers, charts, plain text, errors, threads."""

import json
import threading
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from streamlit.testing.v1 import AppTest

from frontend.fallback import client, conversation
from frontend.fallback.tests.conftest import (
    HEALTH_OK,
    LOCAL_NOT_CONFIGURED,
    THREAD_ID_PATTERN,
    FakeApi,
    ask,
    ask_reply,
    chart,
    citation,
    raising,
    respond,
    rows,
)
from orchestrator.api_contract import MAX_CHART_ROWS

PLAIN_TEXT_PROBE = "[click](javascript:alert(1)) <img src=x onerror=alert(1)> **bold**"
LINE_BREAK_ANSWER = "a\n\nHeading\nb"
SAFE_TYPES = {"text", "dataframe", "vega_lite_chart"}
EXAMPLE_ZERO = "What were Apple's total net sales in 2023?"


def walk(block: Any) -> Iterator[Any]:
    """Every node below a block, depth first."""
    for node in block.children.values():
        yield node
        if hasattr(node, "children"):
            yield from walk(node)


def all_nodes(at: AppTest) -> list[Any]:
    return [*walk(at.main), *walk(at.sidebar)]


def texts(at: AppTest) -> list[str]:
    return [t.value for t in at.text]


def badges(at: AppTest) -> list[str]:
    return [m.value for m in at.markdown if "-badge[" in m.value]


def has_badge(at: AppTest, label: str) -> bool:
    return any(label in value for value in badges(at))


def vega_marks(at: AppTest) -> list[str]:
    marks = []
    for element in at.get("vega_lite_chart"):
        mark = json.loads(element.proto.spec)["mark"]
        marks.append(mark["type"] if isinstance(mark, dict) else mark)
    return marks


def cells(at: AppTest, index: int = 0) -> list[Any]:
    return at.dataframe[index].value.to_numpy().flatten().tolist()


def started(at: AppTest) -> AppTest:
    at.run()
    assert not at.exception
    return at


def asked(at: AppTest, question: str = "Any question?") -> AppTest:
    ask(at, question)
    assert not at.exception
    return at


def assert_no_unsafe_nodes(at: AppTest) -> None:
    """Server text may sit only in text, dataframe and chart nodes."""
    for node in all_nodes(at):
        assert node.type != "html"
        if node.type not in SAFE_TYPES:
            dump = str(node.proto)
            assert "onerror" not in dump
            assert "javascript:" not in dump


# ---------------------------------------------------------------- health


def test_first_run_fetches_health_once_and_shows_components(app: AppTest, fake_api: FakeApi):
    """Catches a page that skips the status panel or fetches health more than once."""
    started(app)
    assert fake_api.health_calls() == 1
    assert has_badge(app, "Status: ok")
    for line in ("llm: up", "qdrant: up", "postgres: up"):
        assert line in texts(app)


def test_plain_rerun_keeps_health_and_refresh_fetches_once_more(app: AppTest, fake_api: FakeApi):
    """Catches a page that refetches health on every rerun or ignores the refresh button."""
    started(app)
    app.run()
    assert fake_api.health_calls() == 1
    app.button(key="refresh_health").click()
    app.run()
    assert not app.exception
    assert fake_api.health_calls() == 2


def test_degraded_health_shows_badge_and_component_state(app: AppTest, fake_api: FakeApi):
    """Catches a page that shows 'ok' whatever the health body says."""
    body = {"status": "degraded", "components": {**HEALTH_OK["components"], "qdrant": "down"}}
    fake_api.health = respond(body=body)
    started(app)
    assert has_badge(app, "Status: degraded")
    assert "qdrant: down" in texts(app)


def test_unreachable_health_shows_unknown_and_questions_still_work(app: AppTest, fake_api: FakeApi):
    """Catches a page that crashes or blocks questions when the health call fails."""
    fake_api.health = raising(httpx.ConnectError("down"))
    started(app)
    assert has_badge(app, "Status unknown")
    assert client.UNREACHABLE in texts(app)
    asked(app)
    assert ask_reply()["answer"] in texts(app)


# --------------------------------------------------------------- answers


@pytest.mark.parametrize(
    ("outcome", "label"),
    [
        ("answered", "Answered"),
        ("not_found", "Not found"),
        ("refused", "Refused"),
        ("clarify", "Needs clarification"),
    ],
)
def test_outcome_badge_and_answer_text(app: AppTest, fake_api: FakeApi, outcome: str, label: str):
    """Catches a page that shows one badge for every outcome or hides the answer text."""
    reply = ask_reply(outcome=outcome, answer=f"Reply for {outcome}.")
    if outcome != "answered":
        reply = {**reply, "citations": [], "chart": None}
    fake_api.ask = respond(body=reply)
    started(app)
    asked(app)
    assert has_badge(app, label)
    assert f"Reply for {outcome}." in texts(app)


def test_two_citations_list_numbered_sources_in_expander(app: AppTest, fake_api: FakeApi):
    """Catches wrong numbering, a missing source label, or a missing dash for an empty ticker."""
    second = citation(
        id="late_payments:AAPL:7", source="sql", ticker=None, text="Vendor paid 12 days late."
    )
    fake_api.ask = respond(body=ask_reply(citations=[citation(), second]))
    started(app)
    asked(app)
    shown = texts(app)
    assert "1. 10-K passage, ticker AAPL, reference rag:1" in shown
    assert "2. ERP database, ticker —, reference late_payments:AAPL:7" in shown
    assert citation()["text"] in shown
    assert "Vendor paid 12 days late." in shown
    assert "Sources (2)" in [e.label for e in app.expander]


def test_known_warning_codes_get_plain_words_and_others_stay_as_is(app: AppTest, fake_api: FakeApi):
    """Catches a page that shows bare codes, drops the code, or rewrites an unlisted warning."""
    codes = ["PRUNED", "UNVERIFIED", "ROUTING_FALLBACK"]
    fake_api.ask = respond(body=ask_reply(warnings=codes))
    started(app)
    asked(app)
    shown = [t for t in texts(app) if t.startswith("Warning")]
    assert shown == [
        "Warning: sentences the evidence did not support were removed (PRUNED).",
        "Warning: the check could not tie the answer to its evidence (UNVERIFIED).",
        "Warning: ROUTING_FALLBACK",
    ]


def test_warning_and_meta_caption_are_shown(app: AppTest, fake_api: FakeApi):
    """Catches a page that drops warnings or formats the latency and model label wrongly."""
    fake_api.ask = respond(body=ask_reply(warnings=["ROUTING_FALLBACK"]))
    started(app)
    asked(app)
    assert "Warning: ROUTING_FALLBACK" in texts(app)
    assert "Cloud model, 1.2 s" in [c.value for c in app.caption]


# ---------------------------------------------------------------- charts


@pytest.mark.parametrize(("kind", "mark"), [("bar", "bar"), ("line", "line"), ("pie", "arc")])
def test_chart_kinds_render_figure_and_table_view(
    app: AppTest, fake_api: FakeApi, kind: str, mark: str
):
    """Catches a wrong mark per chart type or a missing table view next to the figure."""
    fake_api.ask = respond(body=ask_reply(chart=chart(kind)))
    started(app)
    asked(app)
    assert vega_marks(app) == [mark]
    assert "Late payments by vendor" in texts(app)
    assert "Table view" in [e.label for e in app.expander]
    assert len(app.dataframe) == 1
    assert cells(app) == ["Acme Supply", "3", "Globex Parts", "1"]


def test_table_chart_shows_only_the_table(app: AppTest, fake_api: FakeApi):
    """Catches a table chart drawn as a figure."""
    fake_api.ask = respond(body=ask_reply(chart=chart("table")))
    started(app)
    asked(app)
    assert not app.get("vega_lite_chart")
    assert len(app.dataframe) == 1
    assert cells(app) == ["Acme Supply", "3", "Globex Parts", "1"]
    assert "Late payments by vendor" in texts(app)


def test_no_chart_means_no_figure_and_no_table(app: AppTest, fake_api: FakeApi):
    """Catches a page that draws an empty chart panel when the reply has no chart."""
    started(app)
    asked(app)
    assert not app.get("vega_lite_chart")
    assert not app.dataframe


def test_bar_without_x_field_does_not_crash(app: AppTest, fake_api: FakeApi):
    """Catches a crash when the chart has no category field."""
    fake_api.ask = respond(body=ask_reply(chart=chart("bar", x_field=None)))
    started(app)
    asked(app)
    assert len(app.dataframe) == 1


def test_bar_without_y_fields_shows_table_only(app: AppTest, fake_api: FakeApi):
    """Catches a figure drawn with nothing to plot."""
    fake_api.ask = respond(body=ask_reply(chart=chart("bar", y_fields=[])))
    started(app)
    asked(app)
    assert not app.get("vega_lite_chart")
    assert len(app.dataframe) == 1


def test_chart_with_no_rows_does_not_crash(app: AppTest, fake_api: FakeApi):
    """Catches a crash on an empty data list."""
    fake_api.ask = respond(body=ask_reply(chart=chart("bar", data=[])))
    started(app)
    asked(app)
    assert "Late payments by vendor" in texts(app)


def test_bar_with_two_y_fields_renders(app: AppTest, fake_api: FakeApi):
    """Catches a crash when a bar chart has several value series."""
    rows = [{"vendor_name": "Acme Supply", "late_count": 3, "paid_count": 9}]
    spec = chart("bar", y_fields=["late_count", "paid_count"], data=rows)
    fake_api.ask = respond(body=ask_reply(chart=spec))
    started(app)
    asked(app)
    assert vega_marks(app) == ["bar"]


def test_chart_with_the_maximum_rows_shows_all_of_them(app: AppTest, fake_api: FakeApi):
    """Catches a table view that cuts the rows to a smaller limit."""
    fake_api.ask = respond(body=ask_reply(chart=chart("bar", data=rows(MAX_CHART_ROWS))))
    started(app)
    asked(app)
    assert len(app.dataframe[0].value) == MAX_CHART_ROWS


def test_chart_over_the_row_limit_is_an_unreadable_reply(app: AppTest, fake_api: FakeApi):
    """Catches a page that accepts a chart the contract rejects."""
    too_many = chart("bar", data=rows(MAX_CHART_ROWS + 1))
    fake_api.ask = respond(body=ask_reply(chart=too_many))
    started(app)
    asked(app)
    assert client.UNREADABLE in texts(app)
    assert has_badge(app, "Not answered")
    assert not app.get("vega_lite_chart")


# ------------------------------------------------------------ plain text


def hostile_reply() -> dict[str, Any]:
    probe = PLAIN_TEXT_PROBE
    rows = [{probe: probe, "n": 3, "note": probe}, {probe: "b", "n": 1, "note": "x"}]
    return ask_reply(
        answer=probe,
        warnings=[probe],
        citations=[citation(id=probe, ticker=probe, text=probe)],
        chart=chart("bar", title=probe, x_field=probe, y_fields=["n"], data=rows),
    )


def test_server_text_is_shown_character_for_character_as_plain_text(
    app: AppTest, fake_api: FakeApi
):
    """Catches server text sent through markdown, html, captions, labels or alt text."""
    probe = PLAIN_TEXT_PROBE
    fake_api.ask = respond(body=hostile_reply())
    started(app)
    asked(app)
    shown = texts(app)
    assert shown.count(probe) >= 3
    assert f"Warning: {probe}" in shown
    assert f"1. 10-K passage, ticker {probe}, reference {probe}" in shown
    frame = app.dataframe[0].value
    assert probe in list(frame.columns)
    assert probe in cells(app)
    assert_no_unsafe_nodes(app)


def test_answer_line_breaks_are_kept(app: AppTest, fake_api: FakeApi):
    """Catches collapsing or trimming the line breaks of an answer."""
    fake_api.ask = respond(body=ask_reply(answer=LINE_BREAK_ANSWER))
    started(app)
    asked(app)
    assert LINE_BREAK_ANSWER in texts(app)


def test_error_detail_from_the_server_is_plain_text(app: AppTest, fake_api: FakeApi):
    """Catches a 503 detail shown through markdown or an error box."""
    fake_api.ask = respond(503, {"detail": PLAIN_TEXT_PROBE})
    started(app)
    asked(app)
    assert PLAIN_TEXT_PROBE in texts(app)
    assert_no_unsafe_nodes(app)


# ----------------------------------------------------------------- mode


def test_mode_choice_defaults_to_cloud_and_is_sent(app: AppTest, fake_api: FakeApi):
    """Catches a wrong default, wrong labels, or a mode that is not sent."""
    started(app)
    radio = app.radio(key="mode")
    assert radio.label == "Language model"
    assert list(radio.options) == ["Cloud", "Local"]
    assert radio.value == "Cloud"
    asked(app)
    assert fake_api.ask_bodies()[0]["mode"] == "cloud"


def test_mode_radio_is_disabled_with_the_two_captions(app: AppTest):
    """Catches a Local choice offered as working or captions that hide that Ollama is not set up."""
    started(app)
    radio = app.radio(key="mode")
    assert radio.disabled
    assert list(radio.proto.captions) == [
        "Hosted model API",
        "Ollama, not configured on this machine",
    ]


def test_server_line_for_local_not_configured_is_shown(app: AppTest, fake_api: FakeApi):
    """Catches a page that replaces the server's own 503 line with a generic one."""
    line = LOCAL_NOT_CONFIGURED
    fake_api.ask = respond(503, {"detail": line})
    started(app)
    asked(app)
    assert line in texts(app)
    assert has_badge(app, "Not answered")


# ---------------------------------------------------------------- errors


@pytest.mark.parametrize(
    ("handler", "line"),
    [
        (raising(httpx.ConnectError("refused")), client.UNREACHABLE),
        (raising(httpx.ReadTimeout("slow")), client.TIMED_OUT),
        (respond(413, {"detail": "too big"}), client.TOO_LARGE),
        (
            respond(
                422,
                {
                    "detail": [
                        {"type": "x", "loc": ["body"], "msg": "bad", "input": "ECHOED-MARKER"}
                    ]
                },
            ),
            client.INVALID,
        ),
        (respond(500, {"detail": "boom"}), client.INTERNAL),
        (
            respond(503, {"detail": "LLM unavailable"}, headers={"Retry-After": "20"}),
            "LLM unavailable (try again in 20 seconds)",
        ),
    ],
)
def test_failures_show_one_friendly_line(app: AppTest, fake_api: FakeApi, handler: Any, line: str):
    """Catches a page that crashes, shows a trace, or echoes the server's body."""
    fake_api.ask = handler
    started(app)
    asked(app)
    assert line in texts(app)
    assert has_badge(app, "Not answered")
    everything = (
        texts(app) + [m.value for m in app.markdown] + [str(n.proto) for n in all_nodes(app)]
    )
    assert not any("Traceback" in item for item in everything)
    assert not any("ECHOED-MARKER" in item for item in everything)


# --------------------------------------------------------------- threads


def sequence(*replies: dict[str, Any]) -> Any:
    queue = list(replies)
    return lambda _request: httpx.Response(200, json=queue.pop(0))


def test_both_questions_send_the_same_valid_thread_id(app: AppTest, fake_api: FakeApi):
    """Catches a page that sends no thread id, a new one per question, or an invalid one."""
    started(app)
    asked(app, "First?")
    asked(app, "Second?")
    first, second = fake_api.ask_bodies()
    assert first["thread_id"] == second["thread_id"]
    assert THREAD_ID_PATTERN.match(first["thread_id"])


def test_clarify_then_follow_up_lists_newest_first(app: AppTest, fake_api: FakeApi):
    """Catches a page that shows oldest first or forgets earlier turns."""
    fake_api.ask = sequence(
        ask_reply(outcome="clarify", answer="Which year?", citations=[]),
        ask_reply(answer="Fiscal 2023 sales."),
    )
    started(app)
    asked(app, "Sales?")
    asked(app, "2023")
    shown = texts(app)
    assert shown.index("Fiscal 2023 sales.") < shown.index("Which year?")
    first, second = fake_api.ask_bodies()
    assert first["thread_id"] == second["thread_id"]


def test_new_conversation_clears_turns_and_changes_thread(app: AppTest, fake_api: FakeApi):
    """Catches a reset that keeps old turns or the old thread id."""
    started(app)
    asked(app)
    app.button(key="new_conversation").click()
    app.run()
    assert not app.exception
    assert ask_reply()["answer"] not in texts(app)
    asked(app)
    first, second = fake_api.ask_bodies()
    assert first["thread_id"] != second["thread_id"]


def test_reply_after_a_reset_is_dropped(app: AppTest, fake_api: FakeApi):
    """Catches a late reply from an earlier conversation showing up in the new one."""
    started(app)
    talk = app.session_state["conversation"]

    def reset_then_reply(_request: httpx.Request) -> httpx.Response:
        talk.restart()
        return httpx.Response(200, json=ask_reply())

    fake_api.ask = reset_then_reply
    asked(app)
    assert ask_reply()["answer"] not in texts(app)
    app.run()
    assert len(fake_api.ask_bodies()) == 1


def test_widget_event_while_a_question_is_in_flight_keeps_one_request_and_its_mode(
    app: AppTest, fake_api: FakeApi, monkeypatch: pytest.MonkeyPatch
):
    """Catches re-sending the question, reading the mode again, or losing the reply."""
    release = threading.Event()

    def slow_reply(_request: httpx.Request) -> httpx.Response:
        release.wait(60)
        return httpx.Response(200, json=ask_reply())

    fake_api.ask = slow_reply
    monkeypatch.setattr(conversation, "ANSWER_WAIT_S", 0.01)
    started(app)
    asked(app)
    assert has_badge(app, "Waiting for the answer")
    app.button(key="refresh_health").click()
    app.run()
    assert not app.exception
    monkeypatch.setattr(conversation, "ANSWER_WAIT_S", 60)
    release.set()
    app.run()
    assert not app.exception
    assert ask_reply()["answer"] in texts(app)
    assert len(fake_api.ask_bodies()) == 1
    assert fake_api.ask_bodies()[0]["mode"] == "cloud"


# -------------------------------------------------------- question check


def test_question_box_label(app: AppTest):
    """Catches a changed label on the question box."""
    started(app)
    assert app.text_area(key="question").label == "Your question"


def test_empty_question_warns_and_sends_nothing(app: AppTest, fake_api: FakeApi):
    """Catches a request sent for an empty question."""
    started(app)
    asked(app, "")
    assert client.EMPTY_QUESTION in [w.value for w in app.warning]
    assert not fake_api.ask_bodies()


def test_too_long_question_warns_keeps_text_and_sends_nothing(app: AppTest, fake_api: FakeApi):
    """Catches a long question sent anyway or wiped from the box."""
    long_question = "a" * 2001
    started(app)
    asked(app, long_question)
    assert client.LONG_QUESTION in [w.value for w in app.warning]
    assert not fake_api.ask_bodies()
    assert app.text_area(key="question").value == long_question


def test_padded_question_is_sent_as_typed_and_box_clears(app: AppTest, fake_api: FakeApi):
    """Catches a page that trims the question, rejects padded input, or keeps the text."""
    typed = "  " + "a" * 2000 + "  "
    started(app)
    asked(app, typed)
    assert [b["question"] for b in fake_api.ask_bodies()] == [typed]
    assert app.text_area(key="question").value == ""


def test_example_button_fills_the_question_box(app: AppTest):
    """Catches an example button that does not fill the box."""
    started(app)
    app.button(key="example_0").click()
    app.run()
    assert not app.exception
    assert app.text_area(key="question").value == EXAMPLE_ZERO


# ------------------------------------------------- values the contract rejects


@pytest.mark.parametrize("cell", [b"true", b"1e400"])
def test_chart_cell_outside_the_contract_is_an_unreadable_reply(
    app: AppTest, fake_api: FakeApi, cell: bytes
):
    """Catches a page that accepts a boolean or infinite number as a chart cell."""
    raw = json.dumps(ask_reply(chart=chart("bar", data=[{"vendor_name": "A", "late_count": 0}])))
    body = raw.replace('"late_count": 0', f'"late_count": {cell.decode()}').encode()
    fake_api.ask = lambda _request: httpx.Response(
        200, content=body, headers={"content-type": "application/json"}
    )
    started(app)
    asked(app)
    assert client.UNREADABLE in texts(app)
    assert has_badge(app, "Not answered")
