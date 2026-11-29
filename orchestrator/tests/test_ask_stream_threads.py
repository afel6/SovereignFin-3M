"""POST /ask/stream on a conversation thread (both checkpointers) and on a route of two tools."""

import sqlite3
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver

from orchestrator.app import create_app
from orchestrator.tests.backend_fakes import (
    STREAM,
    events_of,
    expected_events,
    stub_env,  # noqa: F401 (an autouse fixture)
)
from orchestrator.tests.conftest import APPLE_PASSAGE, CANNED, plan_json

THREAD_ID = "t1"


def two_turns(client, stub_llm, fake_engines) -> None:
    """Ask the same question twice on one thread; each stream must follow its own trace."""
    flow = CANNED["rag"]
    fake_engines.returns.update(flow.returns)
    for _ in range(2):
        stub_llm(list(flow.replies))
        body = {"question": flow.question, "thread_id": THREAD_ID}
        events = events_of(client.post(STREAM, json=body))
        assert events[-1][0] == "answer"
        assert events == expected_events(events[-1][1])


def test_thread_turns_stream_on_the_memory_checkpointer(stub_llm, fake_engines, app_client):
    """Fails a stream whose step hooks break the persistent graph's runs."""
    two_turns(app_client, stub_llm, fake_engines)


def test_thread_turns_stream_on_the_sqlite_checkpointer(stub_llm, fake_engines):
    """Fails a stream whose run context cannot pass the server's own checkpointer."""
    with tempfile.TemporaryDirectory() as folder:
        conn = sqlite3.connect(Path(folder) / "checkpoints.sqlite", check_same_thread=False)
        try:
            saver = SqliteSaver(conn, serde=JsonPlusSerializer(allowed_msgpack_modules=None))
            app = create_app(checkpointer=saver, warm_up=False)
            with TestClient(app, base_url="http://127.0.0.1") as client:
                two_turns(client, stub_llm, fake_engines)
        finally:
            conn.close()


def test_two_tools_each_start_before_they_end_and_before_write(
    stub_llm, fake_engines, app_client, stepped_clock
):
    """Fails a stream that loses a tool run at the same time as another, or reports a tool's end
    after the write step started, or times a step with a clock of its own or rates it unlike the
    trace (kg not ready: failed)."""
    stub_llm([plan_json(routes=["rag", "kg"], companies=["Apple"]), CANNED["rag"].replies[-1]])
    fake_engines.returns.update({"search": [APPLE_PASSAGE], "lookup": NotImplementedError("stub")})
    events = events_of(app_client.post(STREAM, json={"question": "Apple's net sales and sector?"}))
    assert events[-1][0] == "answer"
    steps = [(data["step"], data["status"]) for _, data in events[:-1]]
    ends = {data["step"]: (data["ms"], data["status"]) for _, data in events[:-1] if "ms" in data}
    trace = {item["step"]: (item["ms"], item["status"]) for item in events[-1][1]["trace"]}
    assert ends == trace
    assert {ms for ms, status in ends.values() if status != "skipped"} == {stepped_clock}
    assert len(steps) == len(set(steps))
    for tool, status in (("rag", "ok"), ("kg", "failed")):
        assert ends[tool][1] == status
        assert steps.index((tool, "running")) < steps.index((tool, status))
        assert steps.index((tool, status)) < steps.index(("write", "running"))
