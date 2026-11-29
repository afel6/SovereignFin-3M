"""Tests for evaluation.core.replies: the reply line format and the replies file."""

import json
import time

import pytest

import rag_engine.api
from evaluation.core import arms, replies, runner
from orchestrator import llm
from orchestrator.api_contract import TRACE_ORDER, AskResponse, ChartSpec, Citation, TraceStep
from orchestrator.graph import build_graphs
from orchestrator.tests.conftest import CANNED

LINE_KEYS = ["id", "arm", "started_at", "code_version", "error", "reply"]
REPLY_KEYS = [
    "answer",
    "outcome",
    "citations",
    "chart",
    "route",
    "latency_ms",
    "mode",
    "warnings",
    "trace",
]
T1, T2 = "2026-11-26T10:15:00Z", "2026-11-26T10:16:00Z"


def row(**over: str) -> dict[str, str]:
    base = dict.fromkeys(runner.RUN_COLUMNS, "")
    base.update(
        id="tenk-1",
        kind="tenk",
        arm="system",
        outcome="answered",
        latency_ms="1234",
        started_at=T1,
        code_version="abc1234",
    )
    return {**base, **over}


def traced_reply(answer: str = "Sales were 5 € [E1].\nSecond line.") -> AskResponse:
    return AskResponse(
        answer=answer,
        outcome="answered",
        citations=[
            Citation(id="ctx1", source="rag", ticker="AAPL", text="Net sales were 5 €."),
            Citation(id="company_overview:AAPL", source="sql", ticker=None, text="vendors 3"),
        ],
        chart=ChartSpec(
            chart_type="bar",
            title="Spend",
            x_field="year",
            y_fields=["total"],
            data=[{"year": 2023, "total": 5.5}, {"year": 2024, "total": None}],
        ),
        route=["rag", "sql"],
        latency_ms=0,
        mode="cloud",
        warnings=["W1"],
        trace=[TraceStep(step=step, ms=3, status="ok") for step in TRACE_ORDER],
    )


def app_reads(reply: dict) -> bool:
    """Whether the app's answer shape check would take the reply: every AskResponse field in its
    JSON type, and a trace that is a list when the key is there (never null)."""
    AskResponse.model_validate_json(json.dumps(reply), strict=True)
    return "trace" not in reply or isinstance(reply["trace"], list)


def line_for(started_at: str, rid: str = "tenk-1", arm: str = "system", version: str = "v1") -> str:
    return replies.reply_line(
        row(id=rid, arm=arm, started_at=started_at, code_version=version), traced_reply()
    )


# ---- path and line format


def test_replies_file_sits_beside_the_run_log(tmp_path) -> None:
    """Fails if the replies file goes to a fixed folder instead of beside its own runs.csv."""
    runs = tmp_path / "staged" / "runs.csv"
    assert replies.replies_path(runs) == tmp_path / "staged" / "replies.jsonl"
    assert replies.REPLIES_FILE == "replies.jsonl"


def test_reply_line_holds_the_row_key_and_the_whole_reply_with_the_row_latency() -> None:
    """Fails if a key is missing or reordered, or the reply keeps the graph's latency of 0."""
    data = json.loads(replies.reply_line(row(), traced_reply()))
    assert list(data) == LINE_KEYS
    assert (data["id"], data["arm"], data["started_at"], data["code_version"]) == (
        "tenk-1",
        "system",
        T1,
        "abc1234",
    )
    assert data["error"] is None
    expected = traced_reply().model_copy(update={"latency_ms": 1234}).model_dump(mode="json")
    assert data["reply"] == expected
    assert list(data["reply"]) == REPLY_KEYS
    assert data["reply"]["citations"][0]["text"] == "Net sales were 5 €."
    assert app_reads(data["reply"])


def test_reply_line_is_one_utf8_json_line() -> None:
    """Fails if non-ASCII text is escaped or a line break in the answer splits the line."""
    line = replies.reply_line(row(), traced_reply())
    assert line.endswith("\n")
    assert line.count("\n") == 1
    assert "5 €" in line
    assert "\\u20ac" not in line


def test_reply_line_of_an_errored_ask_stores_its_error_and_no_reply() -> None:
    """Fails if an errored ask gets a made-up reply or loses its error kind."""
    data = json.loads(replies.reply_line(row(outcome="error", error="timeout"), None))
    assert list(data) == LINE_KEYS
    assert (data["error"], data["reply"]) == ("timeout", None)


def test_reply_line_of_a_reply_without_a_trace_has_no_trace_key() -> None:
    """Fails if a reply without a trace is written with "trace": null, which the app refuses."""
    plain = traced_reply().model_copy(update={"trace": None})
    data = json.loads(replies.reply_line(row(arm="baseline"), plain))
    assert "trace" not in data["reply"]
    assert app_reads(data["reply"])


def test_a_real_graph_reply_is_stored_in_the_shape_the_app_reads(monkeypatch) -> None:
    """Fails if the stored reply of a real graph run drops its trace or leaves the /ask shape."""
    flow = CANNED["rag"]
    monkeypatch.setenv("SF_LLM_PROVIDER", "stub")
    monkeypatch.setattr(llm, "stub", llm.StubLLM(flow.replies))
    monkeypatch.setattr(rag_engine.api, "search", lambda *a, **k: flow.returns["search"])
    result = arms.ask_system(build_graphs(None), flow.question, time.monotonic() + 60)
    data = json.loads(replies.reply_line(row(), result.reply))
    assert [step["step"] for step in data["reply"]["trace"]] == list(TRACE_ORDER)
    assert [c["id"] for c in data["reply"]["citations"]] == list(flow.expected_ids)
    assert app_reads(data["reply"])


# ---- sync


def test_sync_keeps_only_the_line_of_each_final_row(tmp_path) -> None:
    """Fails if a stale, orphaned, duplicated, damaged or other-version line survives."""
    path = tmp_path / "replies.jsonl"
    current = line_for(T2)
    other = line_for(T1, rid="tenk-2")
    path.write_text(
        line_for(T1)  # the earlier row of a re-asked pair
        + current
        + other
        + other  # a second copy
        + line_for(T1, rid="tenk-3", version="v0")  # the row has another code version
        + line_for(T1, rid="tenk-9")  # no row at all
        + "[1]\n"
        + '{"id": "tenk-4", "arm"',  # cut off
        encoding="utf-8",
        newline="\n",
    )
    runs = [
        row(started_at=T1, code_version="v1"),
        row(started_at=T2, code_version="v1"),
        row(id="tenk-2", started_at=T1, code_version="v1"),
        row(id="tenk-3", started_at=T1, code_version="v1"),
        row(id="tenk-4", started_at=T1, code_version="v1"),
    ]
    kept = replies.sync(path, runs)
    assert kept == frozenset({("tenk-1", "system"), ("tenk-2", "system")})
    assert path.read_text(encoding="utf-8") == current + other


def test_sync_leaves_a_file_whose_lines_all_match(tmp_path) -> None:
    """Fails if matching lines are dropped or reordered."""
    path = tmp_path / "replies.jsonl"
    text = line_for(T1, rid="tenk-2") + line_for(T1)
    path.write_text(text, encoding="utf-8", newline="\n")
    runs = [
        row(started_at=T1, code_version="v1"),
        row(id="tenk-2", started_at=T1, code_version="v1"),
    ]
    assert replies.sync(path, runs) == frozenset({("tenk-1", "system"), ("tenk-2", "system")})
    assert path.read_text(encoding="utf-8") == text


def test_sync_of_a_missing_file_creates_nothing(tmp_path) -> None:
    """Fails if sync makes a replies file when there is none."""
    path = tmp_path / "replies.jsonl"
    assert replies.sync(path, [row()]) == frozenset()
    assert not path.exists()


def test_sync_refuses_a_replies_file_that_is_not_utf8(tmp_path) -> None:
    """Fails if a damaged file raises a raw decode error instead of one friendly line."""
    path = tmp_path / "replies.jsonl"
    path.write_bytes(b"\xff\xfe{}\n")
    with pytest.raises(ValueError, match="^The replies file is not UTF-8 text"):
        replies.sync(path, [row()])


# ---- write_reply


def test_write_reply_appends_a_new_pair_and_replaces_a_known_one(tmp_path) -> None:
    """Fails if a replaced pair keeps its old line, or another pair's line is lost or changed."""
    path = tmp_path / "replies.jsonl"
    first, second = line_for(T1), line_for(T1, rid="tenk-2")
    path.write_text(first + second, encoding="utf-8", newline="\n")
    again = row(started_at=T2, code_version="v1")
    replies.write_reply(path, again, traced_reply("again"), replace=True)
    new = row(id="tenk-3", started_at=T2, code_version="v1")
    replies.write_reply(path, new, None, replace=False)
    assert path.read_text(encoding="utf-8") == (
        second + replies.reply_line(again, traced_reply("again")) + replies.reply_line(new, None)
    )


def test_write_reply_makes_the_file_and_its_folder(tmp_path) -> None:
    """Fails if the first reply of a fresh output folder is not written."""
    path = tmp_path / "new" / "replies.jsonl"
    replies.write_reply(path, row(), traced_reply(), replace=False)
    assert path.read_bytes() == replies.reply_line(row(), traced_reply()).encode("utf-8")


def test_write_reply_writes_lf_only(tmp_path) -> None:
    """Fails if the file gets the platform's CRLF line ends on Windows."""
    path = tmp_path / "replies.jsonl"
    replies.write_reply(path, row(), traced_reply(), replace=False)
    replies.write_reply(path, row(started_at=T2), traced_reply(), replace=True)
    data = path.read_bytes()
    assert b"\r" not in data
    assert data.count(b"\n") == 1
