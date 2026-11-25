"""Command line: exit codes, the one stderr line, and the written report."""

from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from atlas_kv import index
from atlas_kv.api import KG_MISMATCH, KG_NOT_BUILT
from evaluation.kg import __main__ as cli
from evaluation.kg import harness
from evaluation.kg.tests.kg_fakes import HELD

VECTOR_DIM = 4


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
        harness.Outcome("a", "supplied_by", "kg_on", "answered", ("rag", "kg"), True, False, None),
        harness.Outcome("a", "supplied_by", "kg_off", "not_found", ("rag",), False, False, None),
    ]
    monkeypatch.setattr(harness, "run_retrieval", lambda graphs, questions: canned)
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
    monkeypatch.setattr(harness, "run_retrieval", lambda graphs, questions: [])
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

    def denied(graphs, questions):
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(harness, "run_retrieval", denied)
    code = cli.main(["--kg-dir", str(tmp_path), "--out", str(tmp_path / "out.md")])
    err = capsys.readouterr().err.strip().splitlines()
    assert code == 1
    assert err == [cli.FILE_FAILED.format(reason="Access is denied")]
