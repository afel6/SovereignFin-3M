"""Tests for the core benchmark command line: sample, run and report."""

import csv
import json
import os
import random
import re
from pathlib import Path

import pandas as pd
import pytest

import atlas_kv.api as atlas_api
import database.queries as db_queries
import rag_engine.api as rag_api
import rdl_engine.api as rdl_api
from database.queries import QueryError
from evaluation.core import __main__ as cli
from evaluation.core import arms, db_gold, report, runner, scoring
from evaluation.core import questions as qmod
from orchestrator import llm
from rag_engine.store import RetrievalError

CORE_DIR = Path(cli.__file__).resolve().parent
DRY_RUN_DIR_NAME = "sovereignfin-core-dry-run"
PNG_SIGNATURE = b"\x89PNG"


def make_q(qid, kind="tenk", gold_number=None, gold_ids=()):
    return qmod.Question(
        id=qid,
        kind=kind,
        question=f"Question {qid}?",
        ticker="AAA",
        gold_answer="5" if gold_number is not None else "text",
        gold_number=gold_number,
        gold_ids=tuple(gold_ids),
        source="test",
        db_snapshot="" if kind == "tenk" else "model@snap",
    )


@pytest.fixture
def qfile(tmp_path):
    path = tmp_path / "in" / "questions.csv"
    qmod.write_questions(
        path,
        [
            make_q("tenk-1", gold_number=5.0, gold_ids=("c1",)),
            make_q("tenk-2"),
            make_q(
                "sql-vendors-AAA", kind="sql", gold_number=3.0, gold_ids=("company_overview:AAA",)
            ),
        ],
    )
    return path


def core_files():
    return {
        p.relative_to(CORE_DIR)
        for p in CORE_DIR.rglob("*")
        if "__pycache__" not in p.parts and p.is_file()
    }


def one_line(text):
    stripped = text.strip()
    assert stripped
    assert "\n" not in stripped
    assert "Traceback" not in stripped
    return stripped


@pytest.fixture
def offline_engines(monkeypatch):
    monkeypatch.setattr(rag_api, "search", lambda *a, **k: [])
    monkeypatch.setattr(db_queries, "run_named", lambda *a, **k: [])
    monkeypatch.setattr(rdl_api, "top_anomalies", lambda *a, **k: [])
    monkeypatch.setattr(atlas_api, "lookup", lambda *a, **k: [])
    monkeypatch.setattr(arms, "dense_search", lambda *a, **k: [])
    monkeypatch.setattr(runner, "code_version", lambda: "testver")


class FakeConn:
    """A stand-in database connection that records that it was closed."""

    def __init__(self, events):
        self.events = events
        self.closed = False

    def close(self):
        self.closed = True
        self.events.append(("close", None))


@pytest.fixture
def db_calls(monkeypatch):
    """Record every database and configuration call the command line makes."""
    events = []
    sentinel = FakeConn(events)

    def connect():
        events.append(("connect", None))
        return sentinel

    def check_snapshot(conn, qs):
        events.append(("check", (conn is sentinel, [q.id for q in qs])))

    monkeypatch.setattr(db_gold, "connect", connect)
    monkeypatch.setattr(db_gold, "check_snapshot", check_snapshot)
    monkeypatch.setattr(llm, "ensure_configured", lambda *a, **k: events.append(("ensure", a)))
    return events


@pytest.fixture
def fake_run(monkeypatch, db_calls):
    """Replace runner.run and report.write_report with recorders."""
    calls = []

    def run(
        questions,
        runs_path,
        *,
        arms=runner.ARMS,
        delay_s=runner.DEFAULT_DELAY_S,
        redo_ids=frozenset(),
        llm_label="stub",
    ):
        db_calls.append(("run", None))
        calls.append(
            {
                "ids": [q.id for q in questions],
                "runs_path": Path(runs_path),
                "arms": tuple(arms),
                "delay_s": delay_s,
                "redo_ids": set(redo_ids),
                "llm_label": llm_label,
                "provider": os.environ.get("SF_LLM_PROVIDER"),
                "stub": type(llm.stub).__name__,
            }
        )
        return runner.RunCounts(asked=3, skipped=1, errors=2)

    reports = []

    def write_report(questions, runs_path, out_dir):
        reports.append((Path(runs_path), Path(out_dir)))
        return []

    monkeypatch.setattr(runner, "run", run)
    monkeypatch.setattr(report, "write_report", write_report)
    return calls, reports


def run_args(qfile, out, *extra):
    return ["run", "--questions", str(qfile), "--out-dir", str(out), *extra]


def read_runs(out):
    with (out / "runs.csv").open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def read_replies(out):
    text = (out / "replies.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.split("\n")[:-1]]


def committed_replies():
    """The bytes of the committed replies file, or None while there is none."""
    path = CORE_DIR / "replies.jsonl"
    return path.read_bytes() if path.is_file() else None


# --- run --dry-run (real runner, stub LLM, faked engines) --------------------------------


def test_dry_run_completes_offline_and_writes_all_outputs(
    qfile, tmp_path, capsys, offline_engines, db_calls
):
    out = tmp_path / "out"
    before, committed = core_files(), committed_replies()
    code = cli.main(run_args(qfile, out, "--dry-run", "--delay", "0"))
    captured = capsys.readouterr()
    assert code == 0
    assert captured.err == ""
    assert one_line(captured.out) == f"Asked 5, skipped 0, errors 0; report in {out / 'results.md'}"
    for name in (
        "runs.csv",
        "replies.jsonl",
        "results.csv",
        "results.md",
        "accuracy.png",
        "latency.png",
        "outcomes.png",
    ):
        assert (out / name).is_file()
    assert (out / "accuracy.png").read_bytes().startswith(PNG_SIGNATURE)
    rows = read_runs(out)
    assert len(rows) == 5
    assert {r["llm"] for r in rows} == {"stub"}
    assert {r["code_version"] for r in rows} == {"testver"}
    assert {(r["arm"], r["outcome"], r["error"]) for r in rows} == {
        ("system", "not_found", ""),
        ("baseline", "not_found", ""),
    }
    lines = read_replies(out)
    assert [(x["id"], x["arm"], x["started_at"]) for x in lines] == [
        (r["id"], r["arm"], r["started_at"]) for r in rows
    ]
    assert [x["reply"]["outcome"] for x in lines] == [r["outcome"] for r in rows]
    assert core_files() == before
    assert committed_replies() == committed
    assert db_calls == []


def test_dry_run_is_resumable_and_ids_redo(qfile, tmp_path, capsys, offline_engines):
    out = tmp_path / "out"
    args = run_args(qfile, out, "--dry-run", "--delay", "0")
    assert cli.main(args) == 0
    capsys.readouterr()
    assert cli.main(args) == 0
    assert one_line(capsys.readouterr().out).startswith("Asked 0, skipped 5, errors 0;")
    assert cli.main([*args, "--ids", "tenk-1"]) == 0
    assert one_line(capsys.readouterr().out).startswith("Asked 2, skipped 0, errors 0;")


@pytest.mark.parametrize(
    ("extra", "line_start", "arm_set"),
    [
        (["--arm", "system"], "Asked 3, skipped 0", {"system"}),
        (["--arm", "baseline"], "Asked 2, skipped 0", {"baseline"}),
        (["--limit", "1"], "Asked 2, skipped 0", {"system", "baseline"}),
    ],
)
def test_dry_run_arm_and_limit_select_the_asks(
    qfile, tmp_path, capsys, offline_engines, extra, line_start, arm_set
):
    out = tmp_path / "out"
    assert cli.main(run_args(qfile, out, "--dry-run", "--delay", "0", *extra)) == 0
    assert one_line(capsys.readouterr().out).startswith(line_start)
    assert {r["arm"] for r in read_runs(out)} == arm_set


@pytest.mark.parametrize("initial", [None, "nvidia"])
def test_dry_run_restores_provider_and_stub(qfile, tmp_path, offline_engines, monkeypatch, initial):
    if initial is None:
        monkeypatch.delenv("SF_LLM_PROVIDER", raising=False)
    else:
        monkeypatch.setenv("SF_LLM_PROVIDER", initial)
    stub_before = llm.stub
    assert cli.main(run_args(qfile, tmp_path / "out", "--dry-run", "--delay", "0")) == 0
    assert os.environ.get("SF_LLM_PROVIDER") == initial
    assert llm.stub is stub_before


def test_dry_run_restores_provider_and_stub_when_the_run_fails(
    qfile, tmp_path, monkeypatch, fake_run, capsys
):
    monkeypatch.setenv("SF_LLM_PROVIDER", "nvidia")
    stub_before = llm.stub

    def boom(*a, **k):
        raise llm.LLMError("timeout", "The model took too long.")

    monkeypatch.setattr(runner, "run", boom)
    assert cli.main(run_args(qfile, tmp_path / "out", "--dry-run")) == 1
    assert os.environ.get("SF_LLM_PROVIDER") == "nvidia"
    assert llm.stub is stub_before


def test_dry_run_default_dir_is_in_the_temp_folder_not_the_repository(
    qfile, tmp_path, capsys, offline_engines, monkeypatch
):
    temp = tmp_path / "tmp"
    temp.mkdir()
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(temp))
    before, committed = core_files(), committed_replies()
    args = ["run", "--questions", str(qfile), "--dry-run", "--delay", "0"]
    assert cli.main(args) == 0
    expected = temp / DRY_RUN_DIR_NAME
    assert one_line(capsys.readouterr().out) == (
        f"Asked 5, skipped 0, errors 0; report in {expected / 'results.md'}"
    )
    assert (expected / "results.md").is_file()
    assert len(read_replies(expected)) == 5
    assert core_files() == before
    assert committed_replies() == committed


# --- run with a fake runner ---------------------------------------------------------------


def test_run_passes_the_selection_and_prints_the_counts(qfile, tmp_path, capsys, fake_run):
    calls, reports = fake_run
    out = tmp_path / "out"
    code = cli.main(run_args(qfile, out, "--dry-run", "--delay", "7.5", "--arm", "system"))
    captured = capsys.readouterr()
    assert code == 0
    assert one_line(captured.out) == f"Asked 3, skipped 1, errors 2; report in {out / 'results.md'}"
    assert captured.err == ""
    call = calls[0]
    assert call["ids"] == ["tenk-1", "tenk-2", "sql-vendors-AAA"]
    assert call["runs_path"] == out / "runs.csv"
    assert call["arms"] == ("system",)
    assert call["delay_s"] == 7.5
    assert call["redo_ids"] == set()
    assert call["llm_label"] == "stub"
    assert call["provider"] == "stub"
    assert call["stub"] == "DryRunLLM"
    assert reports == [(out / "runs.csv", out)]


def test_run_defaults_are_both_arms_and_the_default_delay(qfile, tmp_path, fake_run):
    calls, _ = fake_run
    assert cli.main(run_args(qfile, tmp_path / "out", "--dry-run")) == 0
    assert calls[0]["arms"] == ("system", "baseline")
    assert calls[0]["delay_s"] == runner.DEFAULT_DELAY_S


def test_ids_keep_only_those_questions_and_redo_them(qfile, tmp_path, fake_run):
    calls, _ = fake_run
    args = run_args(qfile, tmp_path / "out", "--dry-run", "--ids", "tenk-2,sql-vendors-AAA")
    assert cli.main(args) == 0
    assert calls[0]["ids"] == ["tenk-2", "sql-vendors-AAA"]
    assert calls[0]["redo_ids"] == {"tenk-2", "sql-vendors-AAA"}


def test_limit_keeps_the_first_questions(qfile, tmp_path, fake_run):
    calls, _ = fake_run
    assert cli.main(run_args(qfile, tmp_path / "out", "--dry-run", "--limit", "2")) == 0
    assert calls[0]["ids"] == ["tenk-1", "tenk-2"]


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (["--limit", "0"], "BAD_LIMIT"),
        (["--limit=-1"], "BAD_LIMIT"),
        (["--delay=-1"], "BAD_DELAY"),
    ],
)
def test_bad_limit_and_delay_are_rejected(qfile, tmp_path, capsys, fake_run, extra, message):
    calls, _ = fake_run
    assert cli.main(run_args(qfile, tmp_path / "out", "--dry-run", *extra)) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert one_line(captured.err) == getattr(cli, message)
    assert calls == []


def test_delay_is_checked_after_the_questions_file_and_the_limit(tmp_path, capsys, fake_run):
    calls, _ = fake_run
    missing = ["run", "--questions", str(tmp_path / "none.csv"), "--out-dir", str(tmp_path)]
    assert cli.main([*missing, "--dry-run", "--delay", "-1"]) == 1
    assert one_line(capsys.readouterr().err) == qmod.QUESTIONS_MISSING
    assert calls == []


def test_bad_limit_wins_over_bad_delay(qfile, tmp_path, capsys, fake_run):
    args = run_args(qfile, tmp_path / "out", "--dry-run", "--limit", "0", "--delay", "-1")
    assert cli.main(args) == 1
    assert one_line(capsys.readouterr().err) == cli.BAD_LIMIT


def test_infinite_delay_is_rejected(qfile, tmp_path, capsys, fake_run):
    calls, _ = fake_run
    assert cli.main(run_args(qfile, tmp_path / "out", "--dry-run", "--delay", "inf")) == 1
    assert one_line(capsys.readouterr().err) == cli.BAD_DELAY
    assert calls == []


def test_unknown_id_is_rejected(qfile, tmp_path, capsys, fake_run):
    calls, _ = fake_run
    args = run_args(qfile, tmp_path / "out", "--dry-run", "--ids", "tenk-1,nope-9")
    assert cli.main(args) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    line = one_line(captured.err)
    assert line.startswith(cli.UNKNOWN_IDS.split("{")[0].rstrip())
    assert calls == []


def test_zero_delay_is_accepted(qfile, tmp_path, fake_run):
    calls, _ = fake_run
    assert cli.main(run_args(qfile, tmp_path / "out", "--dry-run", "--delay", "0")) == 0
    assert calls[0]["delay_s"] == 0


def test_real_run_configures_then_checks_the_snapshot_then_runs(
    qfile, tmp_path, monkeypatch, fake_run, db_calls
):
    monkeypatch.setenv("SF_LLM_FAST_MODEL", " fm ")
    monkeypatch.setenv("SF_LLM_STRONG_MODEL", "sm")
    calls, _ = fake_run
    assert cli.main(run_args(qfile, tmp_path / "out")) == 0
    assert [name for name, _ in db_calls] == ["ensure", "connect", "check", "close", "run"]
    assert db_calls[0][1] == ("cloud",)
    assert db_calls[2][1] == (True, ["tenk-1", "tenk-2", "sql-vendors-AAA"])
    assert calls[0]["llm_label"] == "fm|sm"


@pytest.mark.parametrize("extra", [["--ids", "tenk-1"], ["--limit", "2"]])
def test_snapshot_is_checked_only_when_a_selected_question_needs_the_database(
    qfile, tmp_path, fake_run, db_calls, extra
):
    assert cli.main(run_args(qfile, tmp_path / "out", *extra)) == 0
    names = [name for name, _ in db_calls]
    assert names == ["ensure", "run"]


def test_changed_snapshot_stops_before_the_run(qfile, tmp_path, capsys, monkeypatch, fake_run):
    calls, _ = fake_run

    def check(conn, qs):
        raise ValueError(db_gold.DB_CHANGED)

    conn = FakeConn([])
    monkeypatch.setattr(db_gold, "connect", lambda: conn)
    monkeypatch.setattr(db_gold, "check_snapshot", check)
    assert cli.main(run_args(qfile, tmp_path / "out")) == 1
    assert conn.closed
    assert one_line(capsys.readouterr().err) == db_gold.DB_CHANGED
    assert calls == []


def test_unconfigured_llm_stops_before_the_run(qfile, tmp_path, capsys, monkeypatch, fake_run):
    calls, _ = fake_run

    def ensure(*a, **k):
        raise llm.LLMError("not_configured", "The model is not configured.")

    monkeypatch.setattr(llm, "ensure_configured", ensure)
    assert cli.main(run_args(qfile, tmp_path / "out")) == 1
    assert one_line(capsys.readouterr().err) == "The model is not configured."
    assert calls == []


@pytest.mark.parametrize(
    "error",
    [
        llm.LLMError("timeout", "The model took too long."),
        RetrievalError("Search is unavailable."),
        QueryError("The database query failed."),
        ValueError("A value was wrong."),
    ],
)
def test_run_errors_print_one_line_and_exit_one(
    qfile, tmp_path, capsys, monkeypatch, fake_run, error
):
    def boom(*a, **k):
        raise error

    monkeypatch.setattr(runner, "run", boom)
    assert cli.main(run_args(qfile, tmp_path / "out", "--dry-run")) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert one_line(captured.err) == str(error)


def test_os_error_names_the_file_only(qfile, tmp_path, capsys, monkeypatch, fake_run):
    secret = tmp_path / "private-folder" / "runs.csv"

    def boom(*a, **k):
        raise OSError(13, "Permission denied", str(secret))

    monkeypatch.setattr(runner, "run", boom)
    assert cli.main(run_args(qfile, tmp_path / "out", "--dry-run")) == 1
    line = one_line(capsys.readouterr().err)
    assert "runs.csv" in line
    assert "private-folder" not in line
    assert str(tmp_path) not in line


@pytest.mark.parametrize("command", ["run", "report"])
def test_missing_questions_file(tmp_path, capsys, fake_run, command):
    args = [command, "--questions", str(tmp_path / "missing.csv"), "--out-dir", str(tmp_path / "o")]
    if command == "run":
        args.append("--dry-run")
    assert cli.main(args) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert one_line(captured.err) == qmod.QUESTIONS_MISSING


# --- report -------------------------------------------------------------------------------


def test_report_command_writes_only_the_report(qfile, tmp_path, capsys, db_calls):
    out = tmp_path / "out"
    out.mkdir()
    row = {
        "id": "tenk-1", "kind": "tenk", "arm": "system", "outcome": "answered", "error": "",
        "answer": "5", "cited_ids": "c1", "route": "", "warnings": "", "latency_ms": "1000",
        "backoff_429_ms": "0", "llm_attempts": "1", "rate_limited_attempts": "0",
        "llm": "fm|sm", "started_at": "", "code_version": "abc1234",
    }  # fmt: skip
    with (out / "runs.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=runner.RUN_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerow(row)
    code = cli.main(["report", "--questions", str(qfile), "--out-dir", str(out)])
    captured = capsys.readouterr()
    assert code == 0
    assert captured.err == ""
    assert (out / "results.md").is_file()
    assert (out / "results.csv").is_file()
    assert (out / "accuracy.png").read_bytes().startswith(PNG_SIGNATURE)
    assert db_calls == []
    with (out / "results.csv").open(encoding="utf-8", newline="") as handle:
        assert [r["id"] for r in csv.DictReader(handle)] == ["tenk-1"]


# --- sample -------------------------------------------------------------------------------

SEED_FOR_ORDER = 20261125


@pytest.fixture
def sample_env(tmp_path, monkeypatch):
    cleaned = tmp_path / "cleaned.parquet"
    splits = tmp_path / "splits.csv"
    pd.DataFrame({"row_id": [1, 2], "ticker": ["AAA", "BBB"]}).to_parquet(cleaned)
    pd.DataFrame({"row_id": [1, 2], "split": ["test", "test"]}).to_csv(splits, index=False)
    tenk = [
        make_q("tenk-3", gold_number=2.0, gold_ids=("c3",)),
        make_q("tenk-1"),
        make_q("tenk-2", gold_number=7.5, gold_ids=("c2",)),
    ]
    db = [
        make_q("sql-a", kind="sql", gold_number=1.0, gold_ids=("p:1", "p:2")),
        make_q("sql-b", kind="sql", gold_ids=("late:1",)),
        make_q("anomaly-1-X", kind="anomaly", gold_number=9.0, gold_ids=("t9",)),
    ]
    seen = {}
    conn = FakeConn([])
    seen["conn"] = conn

    def sample_tenk(cleaned_df, splits_df, **kwargs):
        seen["cleaned_rows"] = len(cleaned_df)
        seen["splits_rows"] = len(splits_df)
        return list(tenk)

    def build_db_questions(connection, *args, **kwargs):
        seen["conn_ok"] = connection is conn
        return list(db)

    monkeypatch.setattr(qmod, "sample_tenk", sample_tenk)
    monkeypatch.setattr(db_gold, "connect", lambda: conn)
    monkeypatch.setattr(db_gold, "build_db_questions", build_db_questions)
    return cleaned, splits, tenk + db, seen


def test_sample_writes_the_shuffled_questions_and_counts(tmp_path, capsys, sample_env):
    cleaned, splits, expected_all, seen = sample_env
    out = tmp_path / "made" / "questions.csv"
    args = ["sample", "--cleaned", str(cleaned), "--splits", str(splits), "--out", str(out)]
    code = cli.main(args)
    captured = capsys.readouterr()
    assert code == 0
    assert captured.err == ""
    line = one_line(captured.out)
    assert re.search(r"tenk\D*3", line)
    assert re.search(r"sql\D*2", line)
    assert re.search(r"anomaly\D*1", line)
    expected = sorted(expected_all, key=lambda q: q.id)
    random.Random(SEED_FOR_ORDER).shuffle(expected)
    assert qmod.read_questions(out) == expected
    assert seen.pop("conn").closed
    assert seen == {"cleaned_rows": 2, "splits_rows": 2, "conn_ok": True}


@pytest.mark.parametrize("failing", ["sample_tenk", "build_db_questions"])
def test_sample_errors_print_one_line(tmp_path, capsys, monkeypatch, sample_env, failing):
    cleaned, splits, _, _ = sample_env
    module = qmod if failing == "sample_tenk" else db_gold

    def boom(*a, **k):
        raise ValueError("Not enough rows to sample.")

    monkeypatch.setattr(module, failing, boom)
    out = tmp_path / "made" / "questions.csv"
    args = ["sample", "--cleaned", str(cleaned), "--splits", str(splits), "--out", str(out)]
    assert cli.main(args) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert one_line(captured.err) == "Not enough rows to sample."
    assert not out.exists()


def test_sample_missing_input_names_the_file_only(tmp_path, capsys, sample_env):
    _, splits, _, _ = sample_env
    missing = tmp_path / "hidden-dir" / "nope.parquet"
    args = [
        "sample",
        "--cleaned",
        str(missing),
        "--splits",
        str(splits),
        "--out",
        str(tmp_path / "q.csv"),
    ]
    assert cli.main(args) == 1
    line = one_line(capsys.readouterr().err)
    assert "nope.parquet" in line
    assert "hidden-dir" not in line
    assert not (tmp_path / "q.csv").exists()


# --- files that are not UTF-8 text ----------------------------------------------------------


def test_report_on_a_runs_file_that_is_not_utf8_prints_one_friendly_line(
    qfile, tmp_path, capsys, db_calls
):
    out = tmp_path / "out"
    out.mkdir()
    (out / "runs.csv").write_bytes(b"\xff\xfe id,kind\n")
    code = cli.main(["report", "--questions", str(qfile), "--out-dir", str(out)])
    captured = capsys.readouterr()
    assert code == 1
    assert captured.err == runner.RUNS_NOT_UTF8 + "\n"
    assert "codec" not in captured.err
    assert captured.out == ""


def test_dry_run_on_a_latin1_questions_file_prints_one_friendly_line(
    tmp_path, capsys, offline_engines, db_calls
):
    bad = tmp_path / "questions.csv"
    bad.write_bytes("id,question\ncaf\xe9,x\n".encode("latin-1"))
    out = tmp_path / "out"
    code = cli.main(["run", "--dry-run", "--questions", str(bad), "--out-dir", str(out)])
    captured = capsys.readouterr()
    assert code == 1
    assert captured.err == qmod.QUESTIONS_NOT_UTF8 + "\n"
    assert "codec" not in captured.err
    assert captured.out == ""


@pytest.mark.parametrize("bad", ["inf", "1e999", "nan", "text"])
def test_report_with_an_unreadable_attempt_count_is_one_stderr_line(qfile, tmp_path, capsys, bad):
    """Fails if a non-finite or text attempt count gives a traceback or is read as 0."""
    out = tmp_path / "out"
    out.mkdir()
    row = {
        "id": "tenk-1", "kind": "tenk", "arm": "system", "outcome": "answered", "error": "",
        "answer": "5", "cited_ids": "c1", "route": "", "warnings": "", "latency_ms": "1000",
        "backoff_429_ms": "0", "llm_attempts": bad, "rate_limited_attempts": "0",
        "llm": "fm|sm", "started_at": "", "code_version": "abc1234",
    }  # fmt: skip
    with (out / "runs.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=runner.RUN_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerow(row)
    assert cli.main(["report", "--questions", str(qfile), "--out-dir", str(out)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert one_line(captured.err) == scoring.BAD_NUMBER
