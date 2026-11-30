"""Streamlit dashboard for the SovereignFin HTTP API.

Run it from the repository root with: uv run streamlit run frontend/app.py
"""

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import streamlit as st

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from frontend import api_client, connection  # noqa: E402
from orchestrator.api_contract import (  # noqa: E402
    MAX_QUESTION_CHARS,
    AskResponse,
    HealthResponse,
    Mode,
    Outcome,
)

OUTCOME_LABELS: dict[Outcome, str] = {
    "answered": "Answered",
    "not_found": "Not found",
    "refused": "Refused",
    "clarify": "Needs clarification",
}
MAX_HISTORY_TURNS = 50
MODES: dict[str, Mode] = {"Cloud": "cloud", "Local": "local"}


@dataclass(frozen=True)
class Turn:
    question: str
    mode: Mode
    response: AskResponse | api_client.ApiError


def render_turn(turn: Turn, mock: bool) -> None:
    with st.chat_message("user"):
        st.text(turn.question)
    with st.chat_message("assistant"):
        response = turn.response
        if isinstance(response, api_client.ApiError):
            st.markdown("**Request failed**")
            st.text(response.message)
            return

        st.text(OUTCOME_LABELS[response.outcome])
        if mock:
            st.text("Mock answer")
        st.caption(f"{turn.mode.title()} · {response.latency_ms:,} ms")
        st.text(response.answer)
        for warning in response.warnings:
            st.text(warning)

        if response.citations:
            with st.expander(f"Sources ({len(response.citations)})", expanded=True):
                for citation in response.citations:
                    ticker = "—" if citation.ticker is None else citation.ticker
                    st.text(f"{citation.source} · {ticker} · {citation.text}")
                    st.text(f"Reference: {citation.id}")


def render_health(result: HealthResponse | api_client.ApiError) -> None:
    st.subheader("API connection")
    if isinstance(result, api_client.ApiError):
        st.text("Status: disconnected" if result.transport_error else "Status: unavailable")
        st.text(result.message)
        components = dict.fromkeys(("llm", "qdrant", "postgres"), "unknown")
    else:
        st.text(f"Status: {result.status}")
        components = result.components.model_dump()
    for component, status in components.items():
        st.text(f"{component}: {status}")


def check_connection() -> HealthResponse | api_client.ApiError:
    try:
        with connection.create_client() as client:
            return api_client.health(client)
    except connection.ApiConfigurationError as error:
        return api_client.ApiError(str(error))


def ask_question(question: str, mode: Mode) -> AskResponse | api_client.ApiError:
    try:
        with connection.create_client() as client:
            result = api_client.ask(client, question, mode, st.session_state.thread_id)
            if isinstance(result, api_client.ApiError) and result.transport_error:
                st.session_state.api_health = result
            elif isinstance(st.session_state.api_health, api_client.ApiError):
                st.session_state.api_health = api_client.health(client)
            return result
    except connection.ApiConfigurationError as error:
        return api_client.ApiError(str(error))


def submit_question(question: str, mode: Mode, transcript, empty, *, mock: bool) -> None:
    question = question.strip()
    if not 1 <= len(question) <= MAX_QUESTION_CHARS:
        st.error(api_client.INVALID_QUESTION)
        return
    empty.empty()
    with transcript:
        with st.spinner(f"Waiting for the {mode.title()} response…", show_time=True):
            turn = Turn(question, mode, ask_question(question, mode))
            turns = st.session_state.turns
            turns.append(turn)
            if len(turns) > MAX_HISTORY_TURNS:
                del turns[:-MAX_HISTORY_TURNS]
                st.rerun()
        render_turn(turn, mock)


def render_sidebar():
    with st.sidebar:
        st.header("SovereignFin")
        st.caption("Financial intelligence")
        mode = MODES[st.radio("Execution mode", tuple(MODES), key="mode")]
        if st.button("New conversation", key="new_conversation", width="stretch"):
            st.session_state.turns = []
            st.session_state.thread_id = uuid4().hex
        st.divider()
        refresh = st.button("Refresh connection", width="stretch")
        if refresh or "api_health" not in st.session_state:
            with st.spinner("Checking API connection…"):
                st.session_state.api_health = check_connection()
        health_panel = st.container(key="api_status")
    return mode, health_panel


def main() -> None:
    st.set_page_config(
        page_title="SovereignFin | Financial Intelligence", initial_sidebar_state="auto"
    )
    st.html(Path(__file__).with_name("dashboard.css"))
    mock = os.getenv("SF_UI_MOCK", "1") != "0"

    if "turns" not in st.session_state:
        st.session_state.turns = []
        st.session_state.thread_id = uuid4().hex

    mode, health_panel = render_sidebar()

    st.title("Financial intelligence")
    if mock:
        st.info("Mock data · Answers and visualizations contain sample data.")
    st.subheader("Conversation")
    if len(st.session_state.turns) >= MAX_HISTORY_TURNS:
        st.caption(f"Showing the latest {MAX_HISTORY_TURNS} questions in this session.")
    transcript = st.container()
    empty = transcript.empty()
    if not st.session_state.turns:
        empty.caption("Ask about financial disclosures, vendor payments, or transaction anomalies.")
    with transcript:
        for turn in st.session_state.turns:
            render_turn(turn, mock)

    with st.form("ask", clear_on_submit=True):
        question = st.text_input("Financial question", key="question")
        submitted = st.form_submit_button("Send", type="primary")
    if submitted:
        submit_question(question, mode, transcript, empty, mock=mock)

    with health_panel:
        render_health(st.session_state.api_health)


if __name__ == "__main__":
    main()
