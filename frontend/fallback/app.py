"""Fallback dashboard for SovereignFin-3M.

Run it from the repository root with: uv run streamlit run frontend/fallback/app.py
Started there, Streamlit reads .streamlit/config.toml: it listens on 127.0.0.1 only, runs
headless and sends no usage statistics.
"""

import asyncio
import sys
from functools import partial
from pathlib import Path

import streamlit as st

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from frontend.fallback import client, conversation, views  # noqa: E402
from orchestrator.api_contract import AskResponse, HealthResponse, Mode  # noqa: E402

PAGE_TITLE = "SovereignFin-3M"
MODE_CHOICES: dict[str, Mode] = {"Cloud": "cloud", "Local": "local"}
MODE_CAPTIONS = ["Hosted model API", "Ollama, not configured on this machine"]
EXAMPLES = (
    "What were Apple's total net sales in 2023?",
    "Which vendors did Apple pay late in 2023?",
    "Show the top anomalies for Tesla",
)
SPINNER_TEXT = "Looking for an answer. This can take up to 90 seconds."
INTRO = (
    "Ask about 10-K filings, vendor payments and flagged transactions. "
    "Every answer lists its sources."
)
PLACEHOLDER = "For example: What were Apple's total net sales in 2023?"


def _init_state() -> None:
    if "conversation" not in st.session_state:
        st.session_state["conversation"] = conversation.Conversation()
    for key, value in {"health": None, "notice": None, "question": ""}.items():
        st.session_state.setdefault(key, value)


def _refresh_health() -> None:
    st.session_state["health"] = None


def _new_conversation() -> None:
    # Session-state access can stop a callback, so every access comes before the change it guards.
    talk: conversation.Conversation = st.session_state["conversation"]
    st.session_state["notice"] = None
    talk.restart()


def _use_example(text: str) -> None:
    st.session_state["question"] = text
    st.session_state["notice"] = None


def _submit() -> None:
    """Send the typed question once, with the model and API address chosen right now."""
    question = st.session_state["question"]
    problem = client.question_problem(question)
    st.session_state["notice"] = problem
    if problem is not None:
        return
    mode = MODE_CHOICES[st.session_state["mode"]]
    talk: conversation.Conversation = st.session_state["conversation"]
    st.session_state["question"] = ""
    # Sent last: a stop at any session-state access above leaves the question unsent and kept.
    talk.ask(question, partial(_answer, question, mode, client.api_base()))


async def _fetch_status() -> tuple[HealthResponse | client.Failure, client.ServerKind]:
    """The service status and the kind of server that answers, from one client."""
    base = client.api_base()
    async with client.make_client() as http:
        return await client.health(http, base), await client.server_kind(http, base)


async def _fetch_answer(
    question: str, mode: Mode, base: str, thread_id: str
) -> AskResponse | client.Failure:
    async with client.make_client() as http:
        return await client.ask(http, base, question, mode, thread_id)


def _answer(question: str, mode: Mode, base: str, thread_id: str) -> AskResponse | client.Failure:
    """Ask the API from a background thread, which has an event loop of its own."""
    return asyncio.run(_fetch_answer(question, mode, base, thread_id))


def _sidebar() -> None:
    with st.sidebar:
        # /health reports no local model, so Local stays off.
        st.radio(
            "Language model",
            list(MODE_CHOICES),
            captions=MODE_CAPTIONS,
            key="mode",
            index=0,
            disabled=True,
        )
        st.subheader("Service status")
        if st.session_state["health"] is None:
            st.session_state["health"] = asyncio.run(_fetch_status())
        health, server = st.session_state["health"]
        views.render_health(health, server)
        st.button("Refresh status", key="refresh_health", on_click=_refresh_health)
        st.button("New conversation", key="new_conversation", on_click=_new_conversation)


def _question_form() -> None:
    columns = st.columns(len(EXAMPLES))
    for index, (column, text) in enumerate(zip(columns, EXAMPLES, strict=True)):
        column.button(text, key=f"example_{index}", on_click=_use_example, args=(text,))
    with st.form("ask_form", border=False):
        st.text_area("Your question", key="question", placeholder=PLACEHOLDER)
        st.form_submit_button("Ask", key="ask", type="primary", on_click=_submit)
    if st.session_state["notice"]:
        st.warning(st.session_state["notice"])


def _show_conversation() -> None:
    talk: conversation.Conversation = st.session_state["conversation"]
    if any(turn.waiting for turn in talk.turns):
        with st.spinner(SPINNER_TEXT):
            talk.wait_for_answers(conversation.ANSWER_WAIT_S)
    for turn in reversed(talk.turns):
        views.render_turn(turn)


def main() -> None:
    """Draw the page."""
    st.set_page_config(page_title=PAGE_TITLE, page_icon=":material/account_balance:", layout="wide")
    _init_state()
    _sidebar()
    st.title(PAGE_TITLE)
    st.caption(INTRO)
    _question_form()
    _show_conversation()


main()
