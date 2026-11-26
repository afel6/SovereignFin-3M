"""Steps of the question-answering graph: screening, planning, the four tools and the draft.

Every step takes the run state and the run context and returns a partial update as a new dict.
"""

from __future__ import annotations

import time
from collections.abc import Sequence

from langgraph.runtime import Runtime

from atlas_kv import api as kg_api
from database import queries
from orchestrator import (
    answer,
    chart,
    entities,
    evidence,
    guard_out,
    llm,
    messages,
    numbers,
    prompts,
    routing,
    safety,
)
from orchestrator.schemas import Draft, Plan
from orchestrator.state import AskState, Evidence, Result, RunContext, ToolResult
from rag_engine import api as rag_api
from rdl_engine import api as rdl_api

MAX_EFFECTIVE_CHARS = 4000
RAG_K = 5
KG_K = 8
TOOL_NODES = routing.ROUTE_ORDER
DEADLINE_PASSED = "The request ran past its time limit."

_NOT_RUN_ERRORS = (queries.QueryParamsError, queries.UnknownQueryError)


def _exit_result(outcome: str, text: str) -> Result:
    return {
        "answer": text,
        "outcome": outcome,  # type: ignore[typeddict-item]
        "citations": [],
        "chart": None,
        "route": [],
        "warnings": [],
    }


def _check_deadline(runtime: Runtime[RunContext]) -> None:
    if time.monotonic() > runtime.context.deadline:
        raise llm.LLMError("timeout", DEADLINE_PASSED)


def _tool_result(
    items: list[Evidence],
    rows: list[dict] | None = None,
    kind: str | None = None,
    warnings: list[str] | None = None,
) -> ToolResult:
    return {
        "evidence": items,
        "rows": rows or [],
        "chart_kind": kind,
        "warnings": warnings or [],
    }


def guard_in_node(state: AskState, runtime: Runtime[RunContext]) -> dict:
    """Start a turn: join a pending clarification, reset per-turn keys, refuse screened requests."""
    question = state["question"]
    pending = state.get("pending_question")
    effective = (pending + "\n" + question if pending else question)[-MAX_EFFECTIVE_CHARS:]
    update: dict = {
        "effective_question": effective,
        "result": None,
        "warnings": [],
        "rag": None,
        "sql": None,
        "anomaly": None,
        "kg": None,
        "labels": None,
        "draft": None,
        "tickers": [],
        "years": [],
        "routes": [],
        "sql_calls": [],
        "anomaly_calls": [],
        "unknown_names": [],
    }
    if safety.screen(effective) is not None:
        update["result"] = _exit_result("refused", messages.REFUSED)
    return update


def _make_plan(effective: str, ctx: RunContext) -> Plan | None:
    try:
        return llm.complete_json(
            prompts.PLAN_SYSTEM,
            prompts.plan_user(effective),
            Plan,
            tier="fast",
            mode=ctx.mode,
            deadline=ctx.deadline,
        )
    except llm.LLMError as error:
        if error.kind != "bad_output":
            raise
        return None


def plan_node(state: AskState, runtime: Runtime[RunContext]) -> dict:
    """Ask the fast model for a plan, link companies and decide the tools to run."""
    _check_deadline(runtime)
    effective = state["effective_question"]
    plan = _make_plan(effective, runtime.context)
    warnings = [] if plan else [messages.W_ROUTING_FALLBACK]
    linked = entities.link(effective)
    if linked.truncated:
        warnings.append(messages.W_TOO_MANY_COMPANIES)
    decision = routing.decide(effective, plan, linked.tickers)
    update: dict = {
        "tickers": list(linked.tickers),
        "years": list(decision.years),
        "routes": list(decision.routes),
        "sql_calls": list(decision.sql_calls),
        "anomaly_calls": list(decision.anomaly_calls),
        "unknown_names": entities.unknown_names(effective, plan.companies) if plan else [],
        "warnings": [*warnings, *decision.warnings],
    }
    if decision.exit:
        update["result"] = _exit_result(decision.exit, decision.message)
    return update


def rag_node(state: AskState, runtime: Runtime[RunContext]) -> dict:
    """Search the filing passages, keeping only those of the named companies."""
    tickers = state.get("tickers") or []
    passages = rag_api.search(state["effective_question"], tickers or None, RAG_K)
    kept, dropped = evidence.keep_tickers(passages, tickers)
    warnings = [messages.W_OTHER_COMPANY_PASSAGES_DROPPED] if dropped else []
    return {"rag": _tool_result(evidence.passages_evidence(kept), warnings=warnings)}


def sql_node(state: AskState, runtime: Runtime[RunContext]) -> dict:
    """Run each planned named query; a refused query adds a warning and no evidence."""
    calls = state.get("sql_calls") or []
    items: list[Evidence] = []
    rows: list[dict] = []
    warnings: list[str] = []
    for call in calls:
        try:
            found = queries.run_named(call["name"], call["params"])
        except _NOT_RUN_ERRORS:
            if messages.W_SQL_NOT_RUN not in warnings:
                warnings.append(messages.W_SQL_NOT_RUN)
            continue
        ticker = call["params"].get("ticker")
        items += evidence.sql_evidence(call["name"], ticker, call["params"], found)  # type: ignore[arg-type]
        rows += [evidence.chart_row(r) for r in found]
    kind = calls[0]["name"] if calls else None
    return {"sql": _tool_result(items, rows, kind, warnings)}


def anomaly_node(state: AskState, runtime: Runtime[RunContext]) -> dict:
    """Read the top stored anomaly scores, filtered to the question's years when it names any."""
    years = state.get("years") or []
    items: list[Evidence] = []
    rows: list[dict] = []
    warnings: list[str] = []
    for call in state.get("anomaly_calls") or []:
        try:
            hits = rdl_api.top_anomalies(call["ticker"], call["fetch"])
        except queries.QueryParamsError:
            if messages.W_ANOMALY_NOT_RUN not in warnings:
                warnings.append(messages.W_ANOMALY_NOT_RUN)
            continue
        full = len(hits) >= call["fetch"]
        if years:
            hits = [h for h in hits if h.invoice_date.year in years]
        if not hits and years and full:
            # More scores may lie beyond a full fetch, so an empty year filter proves no absence.
            if messages.W_ANOMALY_TRUNCATED not in warnings:
                warnings.append(messages.W_ANOMALY_TRUNCATED)
            continue
        hits = hits[: call["k"]]
        items += evidence.anomaly_evidence(hits, call["ticker"], years)
        rows += [evidence.chart_row(h.model_dump()) for h in hits]
    return {"anomaly": _tool_result(items, rows, "anomaly", warnings)}


def kg_node(state: AskState, runtime: Runtime[RunContext]) -> dict:
    """Look up knowledge-graph facts; a store that is not ready yields no evidence."""
    tickers = state.get("tickers") or []
    try:
        facts = kg_api.lookup(state["effective_question"], tickers or None, KG_K)
    except NotImplementedError:
        return {"kg": _tool_result([], warnings=[messages.W_KG_NOT_READY])}
    return {"kg": _tool_result(evidence.kg_evidence(facts))}


def _year_uncovered(years: Sequence[int], texts: Sequence[str]) -> bool:
    for year in years:
        if year in routing.KNOWN_YEARS:
            continue
        if not any(numbers.has_year(year, text) for text in texts):
            return True
    return False


def _early_exit(state: AskState, items: list[Evidence]) -> tuple[Result, str | None] | None:
    """Apply outcome rules 6-8; return the exit and an extra warning, or None to continue."""
    if not items:
        return _exit_result("not_found", messages.NOT_FOUND), None
    texts = [item["text"] for item in items]
    unknown = state.get("unknown_names") or []
    if not state.get("tickers") and any(not entities.named_in(n, texts) for n in unknown):
        return _exit_result("not_found", messages.UNKNOWN_COMPANY), messages.W_UNKNOWN_COMPANY
    years = routing.question_years(state["effective_question"])
    if _year_uncovered(years, texts):
        return _exit_result("not_found", messages.YEAR_NOT_COVERED), messages.W_OUT_OF_CORPUS_YEAR
    return None


def synthesize_node(state: AskState, runtime: Runtime[RunContext]) -> dict:
    """Apply the no-evidence, unknown-company and year rules, then write the draft answer."""
    results = [state.get(name) for name in TOOL_NODES]
    warnings = list(state.get("warnings") or [])
    for tool in results:
        if tool:
            warnings += tool["warnings"]
    items = [item for tool in results if tool for item in tool["evidence"]]
    early = _early_exit(state, items)
    if early:
        result, extra = early
        return {"warnings": [*warnings, *([extra] if extra else [])], "result": result}
    if state.get("rag") is None and state.get("kg") is None:
        # No prompt is built here, so the prompt's item cap does not apply.
        labels = evidence.label(items, limit=None)
        return {"warnings": warnings, "labels": labels, "draft": answer.template(labels)}
    labels = evidence.label(items)
    _check_deadline(runtime)
    ctx = runtime.context
    draft = llm.complete_json(
        prompts.synth_system(),
        prompts.synth_user(state["effective_question"], labels),
        Draft,
        tier="strong",
        mode=ctx.mode,
        deadline=ctx.deadline,
    )
    return {"warnings": warnings, "labels": labels, "draft": draft.model_dump()}


def guard_out_node(state: AskState, runtime: Runtime[RunContext]) -> dict:
    """Check the draft against the evidence; an anomaly question also quotes its stored hits."""
    draft, labels, question = state["draft"], state["labels"], state["effective_question"]
    result = guard_out.check(draft, labels, question)
    with_hits = answer.with_anomaly_hits(result, draft, labels, question)
    kg_full = len((state.get("kg") or {}).get("evidence", [])) == KG_K
    return {"result": answer.with_kg_partial(with_hits, kg_full)}


def chart_node(state: AskState, runtime: Runtime[RunContext]) -> dict:
    """Attach a chart to an answered result when a cited query or anomaly result has rows."""
    result = state["result"]
    if result["outcome"] != "answered":
        return {}
    cited = [c["id"] for c in result["citations"]]
    spec = chart.build([state.get(name) for name in chart.SOURCE_ORDER], cited)
    return {"result": {**result, "chart": spec}}


def finish_node(state: AskState, runtime: Runtime[RunContext]) -> dict:
    """Seal the result with its route and warnings; keep a clarified question for the next turn."""
    _check_deadline(runtime)
    result = state["result"]
    route = [n for n in TOOL_NODES if state.get(n) is not None]
    warnings = [*(state.get("warnings") or []), *result["warnings"]]
    sealed = guard_out.seal({**result, "route": route, "warnings": warnings})
    clarify = sealed["outcome"] == "clarify"
    return {
        "result": sealed,
        "pending_question": state["effective_question"] if clarify else None,
        "rag": None,
        "sql": None,
        "anomaly": None,
        "kg": None,
        "labels": None,
        "draft": None,
    }
