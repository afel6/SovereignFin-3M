"""Streamlit dashboard for the SovereignFin HTTP API.

Run it from the repository root with: uv run streamlit run frontend/app.py
"""

import sys
import threading
from dataclasses import dataclass, replace
from pathlib import Path
from uuid import uuid4

import streamlit as st
from streamlit.delta_generator import DeltaGenerator

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from frontend import api_client, charts, connection  # noqa: E402
from orchestrator.api_contract import AskResponse, HealthResponse, Mode, Outcome  # noqa: E402

OUTCOME_LABELS: dict[Outcome, str] = {
    "answered": "Answered",
    "not_found": "Not found",
    "refused": "Refused",
    "clarify": "Needs clarification",
}
MAX_HISTORY_TURNS = 50
MODES: dict[str, Mode] = {"Cloud": "cloud", "Local": "local"}
INVALID_QUESTION = api_client.ApiError(api_client.INVALID_QUESTION)
INTERRUPTED = api_client.ApiError("This question was interrupted. Ask it again.")
HEALTH_MAY_HAVE_CHANGED = "Status may have changed; use Refresh connection"
# The one 503 that says nothing about the llm, qdrant or postgres lines of the health panel.
LOCAL_NOT_CONFIGURED = "Local mode is not configured on this machine."


@dataclass(frozen=True)
class Turn:
    question: str
    mode: Mode
    response: AskResponse | api_client.ApiError | None = None  # None while the reply is awaited


def render_turn(turn: Turn) -> None:
    with st.chat_message("user"):
        st.text(turn.question)
    with st.chat_message("assistant"):
        response = turn.response
        if isinstance(response, api_client.ApiError):
            st.text(response.message)
            return

        st.text(OUTCOME_LABELS[response.outcome])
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

        if response.chart is not None:
            charts.show_chart(response.chart)


def render_health(result: HealthResponse | api_client.ApiError, may_have_changed: bool) -> None:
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
    if may_have_changed:
        st.text(HEALTH_MAY_HAVE_CHANGED)


def check_connection() -> HealthResponse | api_client.ApiError:
    try:
        with connection.create_client() as client:
            return api_client.health(client)
    except connection.ApiConfigurationError as error:
        return api_client.ApiError(str(error))


def ask_question(question: str, mode: Mode) -> AskResponse | api_client.ApiError:
    try:
        with connection.create_client() as client:
            return api_client.ask(client, question, mode, st.session_state.thread_id)
    except connection.ApiConfigurationError as error:
        return api_client.ApiError(str(error))


def set_health(result: HealthResponse | api_client.ApiError) -> None:
    st.session_state.api_health = result
    st.session_state.health_may_have_changed = False


def note_reply(reply: AskResponse | api_client.ApiError) -> None:
    """Keep the health panel in step with what /ask just answered."""
    health = st.session_state.get("api_health")
    failed = isinstance(reply, api_client.ApiError)
    if failed and reply.transport_error:
        set_health(reply)
    elif isinstance(health, api_client.ApiError):
        # Dropped, not checked here: the next run draws the answer first and checks last.
        st.session_state.pop("api_health", None)
    elif (failed and reply.status_code == 503 and reply.message != LOCAL_NOT_CONFIGURED) or (
        not failed and isinstance(health, HealthResponse) and health.status == "degraded"
    ):
        st.session_state.health_may_have_changed = True


def settle_interrupted_turn() -> None:
    """A turn still waiting when a run starts lost the run that asked it: say so."""
    with st.session_state.turn_lock:
        turns = st.session_state.turns
        if turns and turns[-1].response is None:
            st.session_state.turns = (*turns[:-1], replace(turns[-1], response=INTERRUPTED))


def finish_turn(waiting: Turn, turns: tuple[Turn, ...]) -> bool:
    """Store turns in place of the waiting turn, unless a later run has settled it."""
    with st.session_state.turn_lock:
        current = st.session_state.turns
        if not current or current[-1] is not waiting:
            return False
        st.session_state.turns = turns
        return True


def submit_question(
    question: str, mode: Mode, transcript: DeltaGenerator, notice: DeltaGenerator
) -> None:
    previous = st.session_state.turns
    waiting = Turn(question, mode)
    turns = (*previous, waiting)[-MAX_HISTORY_TURNS:]
    st.session_state.turns = turns
    slot = transcript.empty()
    with slot.container():
        with st.chat_message("user"):
            st.text(question)
        with st.spinner(f"Waiting for the {mode.title()} response…", show_time=True):
            reply = ask_question(question, mode)
    if reply == INVALID_QUESTION:
        slot.empty()
        finish_turn(waiting, previous)
        notice.error(INVALID_QUESTION.message)
    elif finish_turn(waiting, (*turns[:-1], replace(waiting, response=reply))):
        st.session_state.clear_question = True
        note_reply(reply)
        st.rerun()


def render_sidebar() -> tuple[Mode, bool, DeltaGenerator]:
    with st.sidebar:
        st.header("SovereignFin")
        st.caption("Financial intelligence")
        mode = MODES[st.radio("Execution mode", tuple(MODES), key="mode")]
        if st.button("New conversation", key="new_conversation", width="stretch"):
            st.session_state.turns = ()
            st.session_state.thread_id = uuid4().hex
        st.divider()
        refresh = st.button("Refresh connection", width="stretch")
        # One slot, replaced whole, so no old line stays on screen while a check waits.
        health_panel = st.container(key="api_status").empty()
    return mode, refresh, health_panel


def main() -> None:
    st.set_page_config(
        page_title="SovereignFin | Financial Intelligence", initial_sidebar_state="auto"
    )
    st.html(Path(__file__).with_name("dashboard.css"))

    if "turns" not in st.session_state:
        st.session_state.turns = ()
        st.session_state.thread_id = uuid4().hex
        st.session_state.turn_lock = threading.Lock()
    settle_interrupted_turn()
    if st.session_state.pop("clear_question", False):
        st.session_state.question = ""

    mode, refresh, health_panel = render_sidebar()
    check_due = refresh or "api_health" not in st.session_state
    if not check_due:
        with health_panel.container():
            render_health(st.session_state.api_health, st.session_state.health_may_have_changed)

    st.title("Financial intelligence")
    st.subheader("Conversation")
    turns = st.session_state.turns
    if len(turns) >= MAX_HISTORY_TURNS:
        st.caption(f"Showing the latest {MAX_HISTORY_TURNS} questions in this session.")
    transcript = st.container()
    with transcript:
        if not turns:
            st.caption(
                "Ask about financial disclosures, vendor payments, or transaction anomalies."
            )
        for turn in turns:
            render_turn(turn)

    # The input keeps a question until it is sent, so a refused one can be edited.
    with st.form("ask", clear_on_submit=False):
        question = st.text_input("Financial question", key="question")
        submitted = st.form_submit_button("Send", type="primary")
    # Drawn before a question waits, so an earlier refusal leaves the screen at once.
    notice = st.empty()
    if submitted:
        submit_question(question, mode, transcript, notice)

    # Checked last, so a slow API never hides the conversation or the question input.
    if check_due:
        with health_panel, st.spinner("Checking API connection…"):
            set_health(check_connection())
        with health_panel.container():
            render_health(st.session_state.api_health, st.session_state.health_may_have_changed)


if __name__ == "__main__":
    main()
