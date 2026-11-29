"""Tests for evaluation.core.replies: the reply line format and the replies file."""

import json
import os

import pytest

from evaluation.core import replies
from evaluation.core.tests.conftest import LINE_KEYS, STARTED_AT, TRACE, app_reads, response, row
from orchestrator.api_contract import AskResponse, ChartSpec, Citation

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
T1, T2 = STARTED_AT, "2026-11-26T10:16:00Z"
OLD_MTIME_NS = 1_600_000_000_000_000_000
FULL_REPLY = response(
    answer="Sales were 5 € [E1].\nSecond line.",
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
    warnings=["W1"],
    trace=TRACE,
)


def answering(answer: str) -> AskResponse:
    return FULL_REPLY.model_copy(update={"answer": answer})


def line_for(started_at: str, rid: str = "tenk-1", arm: str = "system", version: str = "v1") -> str:
    return replies.reply_line(
        row(id=rid, arm=arm, started_at=started_at, code_version=version), FULL_REPLY
    )


# ---- path and line format


def test_replies_file_sits_beside_the_run_log(tmp_path) -> None:
    """Fails if the replies file goes to a fixed folder instead of beside its own runs.csv."""
    runs = tmp_path / "staged" / "runs.csv"
    assert replies.replies_path(runs) == tmp_path / "staged" / "replies.jsonl"
    assert replies.REPLIES_FILE == "replies.jsonl"


def test_reply_line_holds_the_row_key_and_the_whole_reply_with_the_row_latency() -> None:
    """Fails if a key is missing or reordered, or the reply keeps the graph's latency of 0."""
    data = json.loads(replies.reply_line(row(), FULL_REPLY))
    assert list(data) == LINE_KEYS
    assert (data["id"], data["arm"], data["started_at"], data["code_version"]) == (
        "tenk-1",
        "system",
        T1,
        "abc1234",
    )
    assert data["error"] is None
    expected = FULL_REPLY.model_copy(update={"latency_ms": 1234}).model_dump(mode="json")
    assert data["reply"] == expected
    assert list(data["reply"]) == REPLY_KEYS
    assert data["reply"]["citations"][0]["text"] == "Net sales were 5 €."
    assert app_reads(data["reply"])


def test_reply_line_is_one_utf8_json_line() -> None:
    """Fails if non-ASCII text is escaped or a line break in the answer splits the line."""
    line = replies.reply_line(row(), FULL_REPLY)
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
    plain = FULL_REPLY.model_copy(update={"trace": None})
    data = json.loads(replies.reply_line(row(arm="baseline"), plain))
    assert "trace" not in data["reply"]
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
    """Fails if matching lines are dropped or reordered, or the file is written again."""
    path = tmp_path / "replies.jsonl"
    text = line_for(T1, rid="tenk-2") + line_for(T1)
    path.write_text(text, encoding="utf-8", newline="\n")
    os.utime(path, ns=(OLD_MTIME_NS, OLD_MTIME_NS))
    runs = [
        row(started_at=T1, code_version="v1"),
        row(id="tenk-2", started_at=T1, code_version="v1"),
    ]
    assert replies.sync(path, runs) == frozenset({("tenk-1", "system"), ("tenk-2", "system")})
    assert path.read_text(encoding="utf-8") == text
    assert path.stat().st_mtime_ns == OLD_MTIME_NS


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


# ---- write_reply and drop_earlier


def test_write_reply_appends_its_line_and_leaves_the_others(tmp_path) -> None:
    """Fails if a written line replaces, reorders or changes a line already in the file."""
    path = tmp_path / "replies.jsonl"
    first, second = line_for(T1), line_for(T1, rid="tenk-2")
    path.write_text(first + second, encoding="utf-8", newline="\n")
    again = row(started_at=T2, code_version="v1")
    replies.write_reply(path, again, None)
    assert path.read_text(encoding="utf-8") == first + second + replies.reply_line(again, None)


def test_drop_earlier_keeps_only_the_newest_line_of_the_pair(tmp_path) -> None:
    """Fails if the pair keeps an earlier line (also one with the same key), loses its newest
    line, or a line of another pair (same id, other arm included) is lost or moved."""
    path = tmp_path / "replies.jsonl"
    same_key = row(started_at=T2, code_version="v1")
    newest = replies.reply_line(same_key, answering("newest"))
    others = line_for(T1, rid="tenk-2") + line_for(T1, arm="baseline")
    path.write_text(
        line_for(T1) + others + replies.reply_line(same_key, answering("older")) + newest,
        encoding="utf-8",
        newline="\n",
    )
    replies.drop_earlier(path, ("tenk-1", "system"))
    assert path.read_text(encoding="utf-8") == others + newest


def test_write_reply_makes_the_file_and_its_folder(tmp_path) -> None:
    """Fails if the first reply of a fresh output folder is not written."""
    path = tmp_path / "new" / "replies.jsonl"
    replies.write_reply(path, row(), FULL_REPLY)
    assert path.read_bytes() == replies.reply_line(row(), FULL_REPLY).encode("utf-8")


def test_write_reply_and_drop_earlier_write_lf_only(tmp_path) -> None:
    """Fails if the file gets the platform's CRLF line ends on Windows."""
    path = tmp_path / "replies.jsonl"
    replies.write_reply(path, row(), FULL_REPLY)
    replies.write_reply(path, row(started_at=T2), FULL_REPLY)
    assert b"\r" not in path.read_bytes()
    replies.drop_earlier(path, ("tenk-1", "system"))
    data = path.read_bytes()
    assert b"\r" not in data
    assert data.count(b"\n") == 1
