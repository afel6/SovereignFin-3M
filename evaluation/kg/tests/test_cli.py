"""Command line: exit codes, the one stderr line, and the written report."""

import json
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from atlas_kv import index
from atlas_kv.api import KG_MISMATCH, KG_NOT_BUILT
from atlas_kv.tests.build_fakes import seal_kg
from evaluation.kg import __main__ as cli
from evaluation.kg import harness
from evaluation.kg.tests.kg_fakes import HELD
from orchestrator import llm

VECTOR_DIM = 4
OUTCOMES_UNWRITABLE = (
    "The outcomes file cannot be written: choose an --outcomes file in a writable folder."
)


def make_outcomes(*ids):
    return [
        harness.Outcome(qid, "supplied_by", arm, "answered", ("rag", "kg"), True, False, None)
        for qid in ids
        for arm in harness.CONFIGS
    ]


def canned_retrieval(outcomes):
    def run(graphs, questions, on_outcome=None):
        for row in outcomes:
            if on_outcome is not None:
                on_outcome(row)
        return outcomes

    return run


def read_lines(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def write_triples(kg_dir: Path) -> None:
    table = pa.table(
        {
            "head": [HELD],
            "relation": ["supplied_by"],
            "tail": ["Alpha"],
            "ticker": pa.array(["TST"], type=pa.string()),
            "source": ["synthetic_db"],
            "source_id": ["1"],
            "confidence": [1.0],
            "extractor": ["t"],
        }
    )
    pq.write_table(table, kg_dir / index.TRIPLES_FILE)
    np.save(kg_dir / index.VECTORS_FILE, np.ones((1, VECTOR_DIM), dtype=np.float32))
    seal_kg(kg_dir)


@pytest.fixture(autouse=True)
def offline_control(monkeypatch, tmp_path) -> None:
    """Keep the real lookup out, and keep the default outcomes file out of the repository."""
    monkeypatch.setattr(harness, "nonsense_control", lambda asked: {})
    monkeypatch.setattr(cli, "DEFAULT_OUTCOMES", tmp_path / "default-outcomes.jsonl")


def test_unbuilt_graph_exits_one_with_one_stderr_line(tmp_path, capsys) -> None:
    """Fails if a missing kg_triples file does not give exit 1 and exactly one stderr line."""
    code = cli.main(["--kg-dir", str(tmp_path), "--out", str(tmp_path / "out.md")])
    captured = capsys.readouterr()
    assert code == 1
    assert len(captured.err.strip().splitlines()) == 1
    assert "not built" in captured.err
    assert not (tmp_path / "out.md").exists()


def test_run_writes_the_report_with_the_verdict_and_exits_zero(
    tmp_path, monkeypatch, capsys
) -> None:
    """Fails if the run does not exit 0 or the --out file lacks the verdict line."""
    write_triples(tmp_path)
    canned = [
        harness.Outcome(
            "supplied_by:A:0", "supplied_by", "kg_on", "answered", ("rag", "kg"), True, False, None
        ),
        harness.Outcome(
            "supplied_by:A:0", "supplied_by", "kg_off", "not_found", ("rag",), False, False, None
        ),
    ]
    monkeypatch.setattr(harness, "run_retrieval", canned_retrieval(canned))
    out = tmp_path / "out.md"
    code = cli.main(["--kg-dir", str(tmp_path), "--out", str(out)])
    assert code == 0
    assert "KG on beats KG off (retrieval): yes" in out.read_text(encoding="utf-8")
    assert capsys.readouterr().out.strip()


def test_mismatched_vectors_exit_one_with_the_load_message_and_no_report(tmp_path, capsys) -> None:
    """Fails if a vectors file of the wrong size does not end as one KG_MISMATCH line."""
    write_triples(tmp_path)
    np.save(tmp_path / index.VECTORS_FILE, np.ones((3, VECTOR_DIM), dtype=np.float32))
    out = tmp_path / "out.md"
    code = cli.main(["--kg-dir", str(tmp_path), "--out", str(out)])
    assert code == 1
    assert capsys.readouterr().err.strip() == KG_MISMATCH
    assert not out.exists()


def test_missing_vectors_exit_one_with_the_not_built_message(tmp_path, capsys) -> None:
    """Fails if triples without vectors do not end as one KG_NOT_BUILT line and no report."""
    write_triples(tmp_path)
    (tmp_path / index.VECTORS_FILE).unlink()
    out = tmp_path / "out.md"
    code = cli.main(["--kg-dir", str(tmp_path), "--out", str(out)])
    assert code == 1
    assert capsys.readouterr().err.strip() == KG_NOT_BUILT
    assert not out.exists()


def test_kg_dir_is_restored_after_success_and_after_failure(tmp_path, monkeypatch) -> None:
    """Fails if index.KG_DIR still points at --kg-dir once main() has returned."""
    original = index.KG_DIR
    index.clear_cache()
    monkeypatch.setattr(harness, "run_retrieval", canned_retrieval([]))
    write_triples(tmp_path)
    assert cli.main(["--kg-dir", str(tmp_path), "--out", str(tmp_path / "out.md")]) == 0
    assert index.KG_DIR == original
    (tmp_path / index.VECTORS_FILE).unlink()
    index.clear_cache()
    assert cli.main(["--kg-dir", str(tmp_path), "--out", str(tmp_path / "o2.md")]) == 1
    assert index.KG_DIR == original


def test_os_error_during_the_run_is_one_line(tmp_path, monkeypatch, capsys) -> None:
    """Fails if an OS error from the run ends in a traceback or is reported as a report error."""
    write_triples(tmp_path)

    def denied(graphs, questions, on_outcome=None):
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(harness, "run_retrieval", denied)
    code = cli.main(["--kg-dir", str(tmp_path), "--out", str(tmp_path / "out.md")])
    err = capsys.readouterr().err.strip().splitlines()
    assert code == 1
    assert err == [cli.FILE_FAILED.format(reason="Access is denied")]


def run_live_stub(asked):
    def run(graphs, questions, pace, max_calls, **kwargs):
        asked.extend(q.id for q in questions)
        rows = [
            harness.Outcome(q.id, q.relation, arm, "answered", ("rag",), False, True, None)
            for q in questions
            for arm in harness.CONFIGS
        ]
        for row in rows:
            kwargs["on_outcome"](row)
        return rows, 4 * len(questions)

    return run


def test_pace_defaults_to_three_seconds() -> None:
    """Fails if the default pause between LLM attempts stays at the old 2.5 seconds."""
    assert cli.parse_args([]).pace == 3.0


def test_outcomes_file_holds_one_json_line_per_ask(tmp_path, monkeypatch) -> None:
    """Fails if --outcomes is not written, or lacks a retrieval row."""
    write_triples(tmp_path)
    monkeypatch.setattr(
        harness,
        "run_retrieval",
        canned_retrieval(make_outcomes("supplied_by:A:0", "supplied_by:B:0")),
    )
    path = tmp_path / "o.jsonl"
    args = ["--kg-dir", str(tmp_path), "--out", str(tmp_path / "out.md"), "--outcomes", str(path)]
    assert cli.main(args) == 0
    rows = read_lines(path)
    assert len(rows) == 4
    assert {row["level"] for row in rows} == {"retrieval"}


def test_live_rows_follow_the_retrieval_rows_and_the_report_names_the_sample(
    tmp_path, monkeypatch
) -> None:
    """Fails if live rows are missing, come first, are labelled retrieval, or the report omits
    the ids asked live."""
    write_triples(tmp_path)
    asked: list[str] = []
    monkeypatch.setattr(
        harness,
        "run_retrieval",
        canned_retrieval(make_outcomes("supplied_by:A:0", "supplied_by:B:0")),
    )
    monkeypatch.setattr(harness, "run_live", run_live_stub(asked))
    monkeypatch.setattr(cli.llm, "ensure_configured", lambda mode: None)
    path, out = tmp_path / "o.jsonl", tmp_path / "out.md"
    args = ["--kg-dir", str(tmp_path), "--out", str(out), "--outcomes", str(path), "--live", "1"]
    assert cli.main(args) == 0
    levels = [row["level"] for row in read_lines(path)]
    assert levels == ["retrieval"] * 4 + ["live"] * 2
    assert len(asked) == 1
    assert f"- Live sample: {asked[0]}" in out.read_text(encoding="utf-8")


def test_each_outcome_is_written_as_soon_as_it_is_asked(tmp_path, monkeypatch) -> None:
    """Fails if the outcomes file is written only after the whole level ran."""
    write_triples(tmp_path)
    path = tmp_path / "o.jsonl"
    seen: list[int] = []

    def run(graphs, questions, on_outcome=None):
        first, second, *_ = make_outcomes("supplied_by:A:0", "supplied_by:B:0")
        on_outcome(first)
        seen.append(len(path.read_text(encoding="utf-8").splitlines()))
        on_outcome(second)
        return [first, second]

    monkeypatch.setattr(harness, "run_retrieval", run)
    args = ["--kg-dir", str(tmp_path), "--out", str(tmp_path / "out.md"), "--outcomes", str(path)]
    assert cli.main(args) == 0
    assert seen == [1]


def _count_asks(monkeypatch) -> list[str]:
    """Replace every route to an LLM ask with a counter; the run must not reach it."""
    asked: list[str] = []

    def retrieval(graphs, questions, on_outcome=None):
        asked.append("retrieval")
        return []

    monkeypatch.setattr(harness, "run_retrieval", retrieval)
    monkeypatch.setattr(harness, "run_live", lambda *a, **k: asked.append("live") or ([], 0))
    return asked


def _refused_run(tmp_path, monkeypatch, capsys, flags):
    """Run with the outcomes file already holding b'old\n'; return (code, stderr)."""
    write_triples(tmp_path)
    asked = _count_asks(monkeypatch)
    path, out = tmp_path / "o.jsonl", tmp_path / "out.md"
    path.write_bytes(b"old\n")
    args = ["--kg-dir", str(tmp_path), "--out", str(out), "--outcomes", str(path), *flags]
    code = cli.main(args)
    assert path.read_bytes() == b"old\n"
    assert not out.exists()
    assert asked == []
    return code, capsys.readouterr().err


def test_live_without_a_key_stops_before_anything_is_written_or_asked(
    tmp_path, monkeypatch, capsys
) -> None:
    """Fails if the key is checked after the outcomes file is opened or after the retrieval pass."""
    monkeypatch.delenv("SF_LLM_PROVIDER", raising=False)
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    code, err = _refused_run(tmp_path, monkeypatch, capsys, ["--live", "1"])
    assert code == 1
    assert err == llm.NVIDIA_NOT_CONFIGURED + "\n"


@pytest.mark.parametrize("pace", ["-1", "nan", "inf"])
def test_pace_must_be_finite_and_not_negative(tmp_path, monkeypatch, capsys, pace) -> None:
    """Fails if a negative, nan or infinite --pace is accepted (a bare `< 0` check lets nan and
    inf through) or is rejected after something was written or asked."""
    code, err = _refused_run(tmp_path, monkeypatch, capsys, [f"--pace={pace}"])
    assert code == 1
    assert err == "--pace must be a finite number, 0 or more.\n"


def test_unwritable_outcomes_path_is_one_stderr_line_and_no_report(
    tmp_path, monkeypatch, capsys
) -> None:
    """Fails if an outcomes path that is a directory gives a traceback, another message, exit
    0, or still writes the report."""
    write_triples(tmp_path)
    monkeypatch.setattr(
        harness, "run_retrieval", canned_retrieval(make_outcomes("supplied_by:A:0"))
    )
    blocked = tmp_path / "blocked"
    blocked.mkdir()
    out = tmp_path / "out.md"
    args = ["--kg-dir", str(tmp_path), "--out", str(out), "--outcomes", str(blocked)]
    code = cli.main(args)
    assert code == 1
    assert capsys.readouterr().err.strip().splitlines() == [OUTCOMES_UNWRITABLE]
    assert not out.exists()


class FailingClose:
    """Wraps an open file; close() closes it for real, then raises OSError."""

    def __init__(self, handle) -> None:
        self.handle = handle

    def write(self, text):
        return self.handle.write(text)

    def flush(self) -> None:
        self.handle.flush()

    def close(self) -> None:
        self.handle.close()
        raise OSError("disk full")


def test_close_failure_does_not_replace_the_earlier_error(tmp_path, monkeypatch, capsys) -> None:
    """Fails if a failing close of the outcomes file replaces the error that ended the run, so
    stderr shows the outcomes-file message instead of the real cause."""
    write_triples(tmp_path)
    monkeypatch.setattr(
        harness, "run_retrieval", canned_retrieval(make_outcomes("supplied_by:A:0"))
    )
    message = "Cloud mode is not configured."

    def unconfigured(mode):
        raise cli.llm.LLMError("config", message)

    monkeypatch.setattr(cli.llm, "ensure_configured", unconfigured)
    real_open = Path.open

    def opening(self, mode="r", *args, **kwargs):
        handle = real_open(self, mode, *args, **kwargs)
        return FailingClose(handle) if self.name == "o.jsonl" else handle

    monkeypatch.setattr(Path, "open", opening)
    path = tmp_path / "o.jsonl"
    args = ["--kg-dir", str(tmp_path), "--out", str(tmp_path / "out.md"), "--outcomes", str(path)]
    code = cli.main([*args, "--live", "1"])
    assert code == 1
    assert capsys.readouterr().err.strip().splitlines() == [message]
