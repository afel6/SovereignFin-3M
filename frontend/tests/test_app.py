import ast
import re
import subprocess
import sys

import pytest

from frontend.tests.conftest import APP, UNTRUSTED, chat_text, contrast, stop_this_run, submit

# Only catches a hang: a cold interpreter start usually takes a few seconds.
PROCESS_TIMEOUT_SECONDS = 120
# Loads app.py as a module, as `streamlit run` does, without running main().
LOAD_APP = (
    "import importlib.util, sys; "
    "spec = importlib.util.spec_from_file_location('dashboard', sys.argv[1]); "
    "spec.loader.exec_module(importlib.util.module_from_spec(spec))"
)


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


COLOUR_SCHEMES = ("@media (prefers-color-scheme: dark)", "@media (prefers-color-scheme: light)")


CHART_TEXT_FILL = re.compile(
    r'\[data-testid="stVegaLiteChart"\] text\s*\{\s*fill:\s*(#[0-9a-f]{6});?\s*\}'
)
MIN_TEXT_CONTRAST = 4.5


def block(css, opening):
    """The block that starts with the given at-rule, or "" when there is none."""
    if (start := css.find(opening)) < 0:
        return ""
    depth = 0
    for end in range(css.index("{", start), len(css)):
        depth += {"{": 1, "}": -1}.get(css[end], 0)
        if depth == 0:
            break
    return css[start : end + 1]


def test_colours_apply_only_inside_a_colour_scheme_block():
    # Streamlit's theme follows the browser's colour scheme. A colour rule outside a scheme
    # block would apply under both themes, for example dark surfaces behind the light theme's
    # dark text, so every colour rule lives in the block of the scheme it is for.
    css = APP.with_name("dashboard.css").read_text(encoding="utf-8")
    outside = css
    for scheme in COLOUR_SCHEMES:
        outside = outside.replace(block(outside, scheme), "")
    assert not re.search(r"#|rgb|hsl|color|background|border|outline", outside)
    # Streamlit fades captions and the spinner's elapsed time, which leaves them under 4.5:1.
    opaque = {
        selector.strip()
        for selectors in re.findall(r"([^{}]+)\{\s*opacity:\s*1;?\s*\}", outside)
        for selector in re.sub(r"/\*.*?\*/", "", selectors, flags=re.S).split(",")
    }
    assert {'[data-testid="stCaptionContainer"]', '[data-testid="stSpinner"] span'} <= opaque


def test_chart_text_is_readable_on_the_light_chart():
    # The light theme draws chart axis and legend text in a grey under 4.5:1 on the white chart.
    css = APP.with_name("dashboard.css").read_text(encoding="utf-8")
    [fill] = CHART_TEXT_FILL.findall(block(css, COLOUR_SCHEMES[1]))
    assert contrast(fill, "#ffffff") >= MIN_TEXT_CONTRAST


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


def test_refusal_is_cleared_before_a_question_waits(dashboard, fake_api):
    # Streamlit fades the last run's elements until this run draws over them: the refusal sits
    # in a slot drawn before the question waits, so it never stays under an accepted question.
    at, _, _ = dashboard
    submit(at.run(), "x" * 2001)
    assert after_form(at) == ["error"]
    fake_api.in_flight["/ask"] = stop_this_run
    submit(at)
    assert after_form(at) == ["empty"]


def test_citation_reference_is_visible_as_plain_text(dashboard):
    at, _, reply = dashboard
    reply["citations"][0]["id"] = UNTRUSTED
    reply["answer"] = "Line one.\n\nLine two."
    submit(at.run())
    assert f"Reference: {UNTRUSTED}" in [item.value for item in at.text]
    assert "Line one.\n\nLine two." in [item.value for item in at.text]
    assert all(UNTRUSTED not in item.value for item in at.markdown)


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


def test_unavailable_detail_is_plain_text(dashboard, fake_api):
    at, _, _ = dashboard
    fake_api.detail = UNTRUSTED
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


INTERRUPTED = "This question was interrupted. Ask it again."


def test_question_interrupted_while_waiting_is_kept(dashboard, fake_api):
    at, requests, _ = dashboard
    fake_api.in_flight["/ask"] = stop_this_run
    submit(at.run(), "Revenue?")
    assert chat_text(at) == ["Revenue?"]  # shown while it waits
    fake_api.in_flight.clear()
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


def test_error_reply_is_one_plain_line(dashboard, fake_api):
    at, _, _ = dashboard
    fake_api.detail = "LLM unavailable"
    submit(at.run())
    assistant = at.chat_message[1]
    assert [item.value for item in assistant.text] == ["LLM unavailable"]
    assert not assistant.markdown


def test_every_dashboard_function_states_its_return_type():
    for module in APP.parent.glob("*.py"):
        tree = ast.parse(module.read_text(encoding="utf-8"))
        functions = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)]
        assert [node.name for node in functions if node.returns is None] == [], module.name
