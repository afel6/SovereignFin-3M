"""Streamlit render functions; server text is shown only as plain text."""

import streamlit as st

from frontend.fallback.charts import build_chart, table_frame
from frontend.fallback.client import Failure, ServerKind
from frontend.fallback.conversation import Turn
from orchestrator.api_contract import AskResponse, ChartSpec, HealthResponse

OUTCOME_BADGES = {
    "answered": ("Answered", ":material/check_circle:", "green"),
    "not_found": ("Not found", ":material/search_off:", "gray"),
    "refused": ("Refused", ":material/block:", "red"),
    "clarify": ("Needs clarification", ":material/help:", "orange"),
}
SOURCE_LABELS = {
    "rag": "10-K passage",
    "sql": "ERP database",
    "anomaly": "Anomaly score",
    "kg": "Knowledge graph",
}
MODE_LABELS = {"cloud": "Cloud model", "local": "Local model"}
MS_PER_SECOND = 1000
NO_TICKER = "—"
WARNING_TEXTS = {
    "PRUNED": "sentences the evidence did not support were removed",
    "UNVERIFIED": "the check could not tie the answer to its evidence",
}


def _render_chart(chart: ChartSpec) -> None:
    with st.container(border=True):
        st.text(chart.title)
        figure = build_chart(chart)
        if figure is None:
            st.dataframe(table_frame(chart), hide_index=True)
            return
        kind = chart.chart_type.capitalize()
        st.altair_chart(figure, alt=f"{kind} chart. The table view lists the same data.")
        with st.expander("Table view"):
            st.dataframe(table_frame(chart), hide_index=True)


def _render_citations(reply: AskResponse) -> None:
    with st.expander(f"Sources ({len(reply.citations)})"):
        for number, citation in enumerate(reply.citations, start=1):
            with st.container(border=True):
                ticker = NO_TICKER if citation.ticker is None else citation.ticker
                source = SOURCE_LABELS[citation.source]
                st.text(f"{number}. {source}, ticker {ticker}, reference {citation.id}")
                st.text(citation.text)


def _render_reply(reply: AskResponse) -> None:
    label, icon, color = OUTCOME_BADGES[reply.outcome]
    st.badge(label, icon=icon, color=color)
    st.text(reply.answer)
    for warning in reply.warnings:
        if warning in WARNING_TEXTS:
            st.text(f"Warning: {WARNING_TEXTS[warning]} ({warning}).")
        else:
            st.text(f"Warning: {warning}")
    if reply.chart is not None:
        _render_chart(reply.chart)
    if reply.citations:
        _render_citations(reply)
    seconds = reply.latency_ms / MS_PER_SECOND
    st.caption(f"{MODE_LABELS[reply.mode]}, {seconds:.1f} s")


def render_turn(turn: Turn) -> None:
    """Show the question and its answer or error."""
    with st.chat_message("user"):
        st.text(turn.question)
    with st.chat_message("assistant"):
        if turn.reply is not None:
            _render_reply(turn.reply)
        elif turn.error is not None:
            st.badge("Not answered", icon=":material/error:", color="red")
            st.text(turn.error)
        else:
            st.badge("Waiting for the answer", icon=":material/hourglass_top:", color="gray")


def render_health(result: HealthResponse | Failure, server: ServerKind) -> None:
    """Show the service status."""
    if isinstance(result, Failure):
        st.badge("Status unknown", icon=":material/help:", color="gray")
        st.text(result.message)
        return
    if result.status == "ok":
        st.badge("Status: ok", icon=":material/check_circle:", color="green")
    else:
        st.badge("Status: degraded", icon=":material/warning:", color="orange")
    for name, state in result.components:
        st.text(f"{name}: {state}")
    if server == "mock":
        st.badge("Mock server: canned answers", icon=":material/science:", color="orange")
    elif server == "live":
        st.text("Server: SovereignFin-3M API")
    else:
        st.text("Server type not identified")
