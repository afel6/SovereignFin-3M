"""POST /ask/stream: a client that leaves cancels the run, between its steps, before each LLM
request (a retry, a resend after an empty reply, a schema repair) of the step in flight, the
answer-writing step's and the stub provider's included, after a retry's backoff wait, and while
the run waits for its conversation thread's turn."""

import asyncio
import json
import threading
import time
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.runtime import Runtime

import orchestrator.graph
import orchestrator.llm as llm
from orchestrator.api_contract import AskRequest
from orchestrator.app import create_app
from orchestrator.state import AskState, RunContext
from orchestrator.tests.backend_fakes import (
    STREAM,
    VALID,
    Answer,
    Script,
    ok,
    raw_scope,
    stub_env,  # noqa: F401 (an autouse fixture)
)
from orchestrator.tests.conftest import APPLE_PASSAGE, CANNED, plan_json

HANG_GUARD_S = 60
LOOPBACK_BASE_URL = "http://127.0.0.1:9/v1"


async def leave_after(app: Any, body: bytes, gate: threading.Event) -> bytes:
    """Run one POST /ask/stream on `app` (lifespan included) whose client disconnects once `gate`
    is set; returns the body bytes sent until then."""
    sent: list[bytes] = []
    unread = [{"type": "http.request", "body": body, "more_body": False}]
    scope = raw_scope([(b"content-length", str(len(body)).encode())], path=STREAM)

    async def receive() -> dict[str, Any]:
        if unread:
            return unread.pop()
        await asyncio.to_thread(gate.wait, HANG_GUARD_S)
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        if message["type"] == "http.response.body":
            sent.append(message.get("body", b""))

    async with app.router.lifespan_context(app):
        await asyncio.wait_for(app(scope, receive, send), HANG_GUARD_S)
    return b"".join(sent)


def watch_runs(monkeypatch: pytest.MonkeyPatch) -> tuple[list[Exception], threading.Event]:
    """graph.answer wrapped to record the exception each run raised and to set the event once
    the run's thread is done."""
    raised: list[Exception] = []
    finished = threading.Event()
    real_answer = orchestrator.graph.answer

    def watched(*args: Any, **kwargs: Any) -> Any:
        try:
            return real_answer(*args, **kwargs)
        except Exception as exc:
            raised.append(exc)
            raise
        finally:
            finished.set()

    monkeypatch.setattr(orchestrator.graph, "answer", watched)
    return raised, finished


def leave_while(gate: threading.Event, release: threading.Event, question: str) -> bytes:
    """Ask `question` on a new app, leave once `gate` is set, then let the run go on."""
    app = create_app(checkpointer=InMemorySaver(), warm_up=False)
    try:
        return asyncio.run(leave_after(app, json.dumps({"question": question}).encode(), gate))
    finally:
        release.set()


def test_a_client_that_leaves_while_a_tool_runs_cancels_the_run(
    monkeypatch, stub_llm, fake_engines
):
    """Fails a stream whose graph runs on after the client left and asks the LLM for the answer."""
    flow = CANNED["rag"]
    stub = stub_llm(list(flow.replies))
    searching, release = threading.Event(), threading.Event()

    def blocked_search(*args: Any, **kwargs: Any) -> list[Any]:
        searching.set()
        release.wait(HANG_GUARD_S)
        return [APPLE_PASSAGE]

    fake_engines.returns.update({**flow.returns, "search": blocked_search})
    raised, finished = watch_runs(monkeypatch)
    sent = leave_while(searching, release, flow.question)
    assert finished.wait(HANG_GUARD_S)
    assert [type(exc) for exc in raised] == [llm.Cancelled]
    assert len(stub.calls) == 1
    assert b"event: answer" not in sent and b"event: error" not in sent


def blocking_request(gate: threading.Event, release: threading.Event) -> Callable[[], None]:
    """A request hook that marks the request in flight and holds it until `release`."""

    def hold() -> None:
        gate.set()
        release.wait(HANG_GUARD_S)

    return hold


@pytest.mark.parametrize(
    "first_reply",
    [httpx.Response(429), ok(""), ok("not json")],
    ids=["retry-after-429", "resend-after-empty", "schema-repair"],
)
def test_a_client_that_leaves_while_the_llm_is_asked_stops_the_next_request(
    first_reply, monkeypatch, fake_engines
):
    """Fails a run that checks for a cancel only between traced steps: after the client left,
    plan's call would still send its retry, its resend or its repair request."""
    flow = CANNED["rag"]
    monkeypatch.setenv("SF_LLM_PROVIDER", "openai_compatible")
    monkeypatch.setenv("SF_LLM_BASE_URL", LOOPBACK_BASE_URL)
    in_flight, release = threading.Event(), threading.Event()
    later = [
        ok(plan_json(routes=["rag"], companies=["Apple"])),
        *(ok(reply) for reply in flow.replies),
    ]
    script = Script([first_reply, *later], on_request=blocking_request(in_flight, release))
    monkeypatch.setattr(llm, "_transport", httpx.MockTransport(script))
    monkeypatch.setattr(llm, "_sleep", lambda seconds: None)
    fake_engines.returns.update(flow.returns)
    raised, finished = watch_runs(monkeypatch)
    sent = leave_while(in_flight, release, flow.question)
    assert finished.wait(HANG_GUARD_S)
    assert len(script.requests) == 1
    assert [type(exc) for exc in raised] == [llm.Cancelled]
    assert b"event: answer" not in sent and b"event: error" not in sent


def hold_request(
    number: int, gate: threading.Event, release: threading.Event
) -> Callable[[], None]:
    """A request hook that holds only the `number`-th request (1-based) until `release`."""
    seen = []

    def hold() -> None:
        seen.append(None)
        if len(seen) == number:
            gate.set()
            release.wait(HANG_GUARD_S)

    return hold


def test_a_client_that_leaves_while_the_answer_is_written_stops_its_retry(
    monkeypatch, fake_engines
):
    """Fails a synthesize step that does not hand the run's cancel to its LLM call: after the
    client left during that request, its 429 would still be retried and the answer written."""
    flow = CANNED["rag"]
    monkeypatch.setenv("SF_LLM_PROVIDER", "openai_compatible")
    monkeypatch.setenv("SF_LLM_BASE_URL", LOOPBACK_BASE_URL)
    in_flight, release = threading.Event(), threading.Event()
    plan, draft = flow.replies
    replies = [ok(plan), httpx.Response(429), ok(draft)]
    script = Script(replies, on_request=hold_request(2, in_flight, release))
    monkeypatch.setattr(llm, "_transport", httpx.MockTransport(script))
    monkeypatch.setattr(llm, "_sleep", lambda seconds: None)
    fake_engines.returns.update(flow.returns)
    raised, finished = watch_runs(monkeypatch)
    sent = leave_while(in_flight, release, flow.question)
    assert finished.wait(HANG_GUARD_S)
    assert len(script.requests) == 2
    assert [type(exc) for exc in raised] == [llm.Cancelled]
    assert b"event: answer" not in sent and b"event: error" not in sent


def test_a_leave_during_the_backoff_after_a_429_sends_no_retry(monkeypatch):
    """Fails a client that checks for a cancel before its backoff wait but not after it: the
    retry would be sent and its answer returned."""
    monkeypatch.setenv("SF_LLM_PROVIDER", "openai_compatible")
    monkeypatch.setenv("SF_LLM_BASE_URL", LOOPBACK_BASE_URL)
    cancelled = threading.Event()
    script = Script([httpx.Response(429), ok(VALID)])
    monkeypatch.setattr(llm, "_transport", httpx.MockTransport(script))
    monkeypatch.setattr(llm, "_sleep", lambda seconds: cancelled.set())
    with pytest.raises(llm.Cancelled):
        llm.complete_json("system", "user", Answer, cancelled=cancelled)
    assert len(script.requests) == 1


@pytest.mark.parametrize("left_before", [True, False], ids=["before-the-request", "before-repair"])
def test_a_cancelled_run_asks_the_stub_llm_nothing_more(left_before, monkeypatch, stub_llm):
    """Fails a stub provider that still answers once the run is cancelled, so only the graph's
    check between steps would stop a stub run (its schema repair is asked and answered)."""
    stub = stub_llm(["not json", VALID])
    cancelled = threading.Event()
    if left_before:
        cancelled.set()
    answer_one = stub.reply

    def answer_and_leave(tier: str, messages: list[llm.Message]) -> str:
        cancelled.set()
        return answer_one(tier, messages)

    monkeypatch.setattr(stub, "reply", answer_and_leave)
    with pytest.raises(llm.Cancelled):
        llm.complete_json("system", "user", Answer, cancelled=cancelled)
    assert len(stub.calls) == (0 if left_before else 1)


def test_a_client_that_leaves_while_its_thread_is_busy_stops_waiting(monkeypatch, stub_llm):
    """Fails a run that, after its client left, keeps a worker waiting for its conversation
    thread's turn until the turn before it ends."""
    stub = stub_llm([])
    busy, waiting = threading.Lock(), threading.Event()

    def busy_turn(thread_id: str) -> threading.Lock:
        waiting.set()
        return busy

    monkeypatch.setattr(orchestrator.graph, "_lock_for", busy_turn)
    raised, finished = watch_runs(monkeypatch)
    app = create_app(checkpointer=InMemorySaver(), warm_up=False)
    body = json.dumps({"question": CANNED["rag"].question, "thread_id": "same"}).encode()
    busy.acquire()
    try:
        sent = asyncio.run(leave_after(app, body, waiting))
        assert finished.wait(HANG_GUARD_S)
    finally:
        busy.release()
    assert [type(exc) for exc in raised] == [llm.Cancelled]
    assert stub.calls == []
    assert b"event: answer" not in sent and b"event: error" not in sent


def test_a_run_cancelled_as_its_turn_comes_does_not_start(monkeypatch, stub_llm):
    """Fails a run that gets its thread's turn in the moment its client leaves and still runs the
    question's input guard."""
    stub_llm([])
    cancelled, guarded = threading.Event(), []

    def acquire(timeout: float) -> bool:
        cancelled.set()  # the client leaves just as the turn before this one ends
        return True

    turn = SimpleNamespace(acquire=acquire, release=lambda: None)
    monkeypatch.setattr(orchestrator.graph, "_lock_for", lambda thread_id: turn)
    guard_in = orchestrator.graph._STEPS["guard_in"]

    def watched_guard_in(state: AskState, runtime: Runtime[RunContext]) -> dict:
        guarded.append(state["question"])
        return guard_in(state, runtime)

    monkeypatch.setitem(orchestrator.graph._STEPS, "guard_in", watched_guard_in)
    graphs = orchestrator.graph.build_graphs(InMemorySaver())
    request = AskRequest(question=CANNED["rag"].question, thread_id="same")
    deadline = time.monotonic() + HANG_GUARD_S
    with pytest.raises(llm.Cancelled):
        orchestrator.graph.answer(graphs, request, deadline, cancelled=cancelled)
    assert guarded == []
