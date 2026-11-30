"""Question-answering graph: compile it once per checkpointer setting and answer one request."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from orchestrator import guard_out, llm, messages, nodes
from orchestrator.api_contract import (
    TRACE_ORDER,
    AskRequest,
    AskResponse,
    TraceStatus,
    TraceStep,
    TraceStepName,
)
from orchestrator.state import AskState, RunContext

if TYPE_CHECKING:
    from langgraph.checkpoint.base import BaseCheckpointSaver

RECURSION_LIMIT = 10
_STEPS = {
    "guard_in": nodes.guard_in_node,
    "plan": nodes.plan_node,
    "rag": nodes.rag_node,
    "sql": nodes.sql_node,
    "anomaly": nodes.anomaly_node,
    "kg": nodes.kg_node,
    "synthesize": nodes.synthesize_node,
    "guard_out": nodes.guard_out_node,
    "chart": nodes.chart_node,
    "finish": nodes.finish_node,
}

# Graph step -> the trace step it is reported as; guard_in and finish are not reported.
TRACE_STEPS = {
    "plan": "plan",
    "rag": "rag",
    "sql": "sql",
    "anomaly": "anomaly",
    "kg": "kg",
    "synthesize": "write",
    "guard_out": "check",
    "chart": "chart",
}
# A tool whose result carries one of these could not run (all or part of its work): "failed".
TOOL_NOT_RUN = frozenset(
    {messages.W_SQL_NOT_RUN, messages.W_ANOMALY_NOT_RUN, messages.W_KG_NOT_READY}
)
MS_PER_SECOND = 1000
NOT_REACHED = (0, "skipped")
# How often a cancellable run that waits for its thread's turn checks whether it was cancelled.
# ponytail: polled, since a lock wait cannot also wake on an event; a Condition if it ever matters
TURN_POLL_S = 0.05

# Hears a trace step start (None) or end ((ms, status), the trace's own entry); runs on the
# graph's worker threads.
StepReport = Callable[[TraceStepName, tuple[int, TraceStatus] | None], None]

_thread_locks: dict[str, threading.Lock] = {}
_thread_locks_guard = threading.Lock()


@dataclass(frozen=True, kw_only=True)
class _ReportedRun(RunContext):
    """A run that reports each trace step as it starts and ends."""

    on_step: StepReport = field(compare=False, repr=False)


@dataclass(frozen=True)
class Graphs:
    """The same graph compiled without a checkpointer (stateless) and with one (persistent)."""

    stateless: Any
    persistent: Any


def _after_guard_in(state: AskState) -> str:
    return "finish" if state.get("result") else "plan"


def _after_plan(state: AskState) -> list[str]:
    return ["finish"] if state.get("result") else list(state["routes"])


def _after_synthesize(state: AskState) -> str:
    return "finish" if state.get("result") else "guard_out"


def _steps(guard: str, retrieval: str) -> dict:
    """The step table for the given switches; a value outside the allowed ones is an error."""
    if guard not in ("on", "off"):
        raise ValueError("guard must be 'on' or 'off'")
    if retrieval not in ("hybrid", "dense"):
        raise ValueError("retrieval must be 'hybrid' or 'dense'")
    steps = dict(_STEPS)
    if retrieval == "dense":
        steps["rag"] = nodes.rag_dense_node
    if guard == "off":
        steps["guard_out"] = nodes.guard_out_off_node
    return steps


def _status(name: str, update: dict) -> str:
    tool = update.get(name) if name in nodes.TOOL_NODES else None
    return "failed" if tool and TOOL_NOT_RUN.intersection(tool["warnings"]) else "ok"


def _report(ctx: RunContext, step: TraceStepName, end: tuple[int, TraceStatus] | None) -> None:
    """Tell a reported run's listener that `step` starts or ended; a cancelled run stops here."""
    llm.stop_if_cancelled(ctx.cancelled)
    if isinstance(ctx, _ReportedRun):
        ctx.on_step(step, end)


def _timed(name: str, step: Callable[[AskState, Runtime[RunContext]], dict]) -> Callable:
    """The step, recording its time and status in the run's trace when it returns."""
    trace_step = TRACE_STEPS[name]

    def run(state: AskState, runtime: Runtime[RunContext]) -> dict:
        ctx = runtime.context
        _report(ctx, trace_step, None)
        started = time.perf_counter()
        update = step(state, runtime)
        ms = round((time.perf_counter() - started) * MS_PER_SECOND)
        ctx.trace[trace_step] = (ms, _status(name, update))
        _report(ctx, trace_step, ctx.trace[trace_step])
        return update

    return run


def _builder(steps: dict) -> StateGraph:
    builder = StateGraph(AskState, context_schema=RunContext)
    for name, step in steps.items():
        builder.add_node(name, _timed(name, step) if name in TRACE_STEPS else step)
    builder.add_edge(START, "guard_in")
    builder.add_conditional_edges("guard_in", _after_guard_in, ["plan", "finish"])
    builder.add_conditional_edges("plan", _after_plan, [*nodes.TOOL_NODES, "finish"])
    for tool in nodes.TOOL_NODES:
        builder.add_edge(tool, "synthesize")
    builder.add_conditional_edges("synthesize", _after_synthesize, ["guard_out", "finish"])
    builder.add_edge("guard_out", "chart")
    builder.add_edge("chart", "finish")
    builder.add_edge("finish", END)
    return builder


def build_graphs(
    checkpointer: BaseCheckpointSaver | None,
    *,
    guard: Literal["on", "off"] = "on",
    retrieval: Literal["hybrid", "dense"] = "hybrid",
) -> Graphs:
    """Compile the question-answering graph for one-shot runs and for per-thread runs.

    The `guard` and `retrieval` switches are for the evaluation; the service builds with the
    defaults (answer guard on, hybrid retrieval).
    """
    builder = _builder(_steps(guard, retrieval))
    stateless = builder.compile()
    persistent = stateless if checkpointer is None else builder.compile(checkpointer=checkpointer)
    return Graphs(stateless=stateless, persistent=persistent)


def _lock_for(thread_id: str) -> threading.Lock:
    with _thread_locks_guard:
        # ponytail: the lock dict is never pruned; prune if thread counts grow
        return _thread_locks.setdefault(thread_id, threading.Lock())


def _take_turn(lock: threading.Lock, ctx: RunContext, deadline: float) -> None:
    """Wait for the thread's lock until `deadline`; a cancelled run stops waiting (Cancelled)."""
    while True:
        left = max(0.0, deadline - time.monotonic())
        wait = left if ctx.cancelled is None else min(left, TURN_POLL_S)
        if lock.acquire(timeout=wait):
            return
        llm.stop_if_cancelled(ctx.cancelled)
        if wait == left:
            raise llm.LLMError("timeout", nodes.DEADLINE_PASSED)


def _run_on_thread(
    graph: Any, question: str, thread_id: str, ctx: RunContext, deadline: float
) -> AskState:
    lock = _lock_for(thread_id)
    _take_turn(lock, ctx, deadline)
    try:
        llm.stop_if_cancelled(ctx.cancelled)  # cancelled as its turn came: the run does not start
        config = {"configurable": {"thread_id": thread_id}, "recursion_limit": RECURSION_LIMIT}
        extra = {"durability": "exit"} if graph.checkpointer else {}
        return graph.invoke({"question": question}, config, context=ctx, **extra)
    finally:
        lock.release()


def answer(
    graphs: Graphs,
    request: AskRequest,
    deadline: float,
    *,
    on_step: StepReport | None = None,
    cancelled: threading.Event | None = None,
) -> AskResponse:
    """Answer one request; `deadline` is an absolute time.monotonic() value.

    With `on_step`, each trace step is reported as it starts and as it ends (the same entry the
    reply's trace holds); once `cancelled` is set, the run raises llm.Cancelled before its next
    trace step or LLM request (a retry, a resend or a schema repair included), and while it waits
    for its thread's turn. A request already sent to the LLM is not stopped.
    """
    ctx = (
        RunContext(request.mode, deadline, cancelled=cancelled)
        if on_step is None
        else _ReportedRun(request.mode, deadline, cancelled=cancelled, on_step=on_step)
    )
    if not request.thread_id:
        config = {"recursion_limit": RECURSION_LIMIT}
        state = graphs.stateless.invoke({"question": request.question}, config, context=ctx)
    else:
        state = _run_on_thread(
            graphs.persistent, request.question, request.thread_id, ctx, deadline
        )
    sealed = guard_out.seal(state["result"])
    return AskResponse(**sealed, latency_ms=0, mode=request.mode, trace=_trace(ctx))


def _trace(ctx: RunContext) -> list[TraceStep]:
    """Every trace step in the fixed order; a step the run did not reach is skipped."""
    steps = [(step, *ctx.trace.get(step, NOT_REACHED)) for step in TRACE_ORDER]
    return [TraceStep(step=step, ms=ms, status=status) for step, ms, status in steps]
