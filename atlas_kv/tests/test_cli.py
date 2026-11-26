"""Tests for the atlas_kv command line (python -m atlas_kv build / kg2kv)."""

import json
import sys

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from atlas_kv import __main__ as cli
from atlas_kv import build, index
from atlas_kv.tests.build_fakes import PAID_ON_TIME, make_data, txn, vendor
from rag_engine import embedding, store

DIM = 3


class FakeEmbedder:
    dim = DIM

    def dense_passages(self, texts):
        return [[float(len(t)), 1.0, 0.0] for t in texts]


@pytest.fixture
def data_dir(tmp_path):
    """A tiny synthetic database: one company, one vendor, one invoice."""
    companies = [("1", "AAPL", "Apple Inc.", "Information Technology")]
    folder, _ = make_data(
        tmp_path, [txn("1", "1", PAID_ON_TIME)], [vendor("1", "Vendor X")], companies
    )
    return folder


def test_build_success_prints_one_summary_line(tmp_path, data_dir, monkeypatch, capsys):
    """Fails if build exits non-zero, prints nothing, or writes the files elsewhere."""
    monkeypatch.setattr(embedding, "get_embedder", lambda: FakeEmbedder())
    out = tmp_path / "kg"
    code = cli.main(["build", "--data-dir", str(data_dir), "--out-dir", str(out)])
    captured = capsys.readouterr()
    assert code == 0
    assert captured.out.strip()
    assert (out / index.TRIPLES_FILE).is_file()
    assert (out / index.VECTORS_FILE).is_file()
    assert (out / index.CORE_FILE).is_file()
    assert captured.err == ""


def test_build_missing_data_dir_is_one_friendly_line(tmp_path, monkeypatch, capsys):
    """Fails if a missing data dir gives a traceback, several lines, or exit 0."""
    monkeypatch.setattr(embedding, "get_embedder", lambda: FakeEmbedder())
    code = cli.main(["build", "--data-dir", str(tmp_path / "nope"), "--out-dir", str(tmp_path)])
    err = capsys.readouterr().err
    assert code == 1
    assert len(err.strip().splitlines()) == 1
    assert "Traceback" not in err


def test_build_models_missing_prints_the_message(tmp_path, data_dir, monkeypatch, capsys):
    """Fails if RetrievalError escapes as a traceback, or the message is lost."""

    def no_models():
        raise store.RetrievalError(embedding.MODELS_MISSING)

    monkeypatch.setattr(embedding, "get_embedder", no_models)
    code = cli.main(["build", "--data-dir", str(data_dir), "--out-dir", str(tmp_path / "kg")])
    err = capsys.readouterr().err
    assert code == 1
    assert err.strip() == embedding.MODELS_MISSING
    assert "Traceback" not in err


def test_kg2kv_writes_dataset_and_split(tmp_path, data_dir, capsys):
    """Fails if kg2kv does not write both JSON files into --out-dir."""
    out = tmp_path / "kv"
    code = cli.main(["kg2kv", "--out-dir", str(out), "--data-dir", str(data_dir)])
    assert code == 0
    items = json.loads((out / "sovfin_kv.json").read_text(encoding="utf-8"))
    split = json.loads((out / "sovfin_kv_split.json").read_text(encoding="utf-8"))
    assert items
    assert split["split_index"] <= len(items)
    captured = capsys.readouterr()
    assert captured.err == ""
    lines = captured.out.splitlines()
    assert len(lines) == 1 and f"{len(items)} items" in lines[0]


def test_kg2kv_runs_without_the_retrieval_packages(tmp_path, data_dir, monkeypatch, capsys):
    """Fails if kg2kv imports the retrieval engine, which the kg dependency group lacks."""
    monkeypatch.setitem(sys.modules, "rag_engine.store", None)
    monkeypatch.setitem(sys.modules, "qdrant_client", None)
    code = cli.main(["kg2kv", "--out-dir", str(tmp_path / "kv"), "--data-dir", str(data_dir)])
    assert code == 0
    assert capsys.readouterr().err == ""


def test_build_without_the_retrieval_packages_is_one_line(tmp_path, data_dir, monkeypatch, capsys):
    """Fails if a build without the rag group ends in a traceback instead of one line."""
    monkeypatch.setitem(sys.modules, "rag_engine.store", None)
    code = cli.main(["build", "--data-dir", str(data_dir), "--out-dir", str(tmp_path / "kg")])
    err = capsys.readouterr().err
    assert code == 1
    assert err.strip() == cli.NEEDS_RAG


def test_kg2kv_unwritable_out_dir_is_one_friendly_line(tmp_path, data_dir, capsys):
    """Fails if a write error prints the raw OS error text or exits zero."""
    blocker = tmp_path / "kv"
    blocker.write_text("a file, not a folder", encoding="utf-8")
    code = cli.main(["kg2kv", "--out-dir", str(blocker), "--data-dir", str(data_dir)])
    err = capsys.readouterr().err.strip().splitlines()
    assert code == 1
    assert len(err) == 1
    assert err[0].startswith("Could not write the key-value dataset: ")
    assert "Errno" not in err[0]


OUT_OF_RANGE_COLUMNS = {
    "timestamp-year-10000": pa.array([253402300800000000], pa.timestamp("us")),
    "date32-max": pa.array([2147483647], pa.date32()),
}


@pytest.mark.parametrize("column", list(OUT_OF_RANGE_COLUMNS), ids=list(OUT_OF_RANGE_COLUMNS))
def test_build_skips_an_m5_file_holding_an_out_of_range_date(
    tmp_path, data_dir, monkeypatch, capsys, column
):
    """Fails a build that lets OverflowError out of reading the M5 file, or merges anything."""
    monkeypatch.setattr(embedding, "get_embedder", lambda: FakeEmbedder())
    plain = tmp_path / "plain"
    assert cli.main(["build", "--data-dir", str(data_dir), "--out-dir", str(plain)]) == 0
    capsys.readouterr()
    out = tmp_path / "kg"
    out.mkdir()
    pq.write_table(pa.table({"seen": OUT_OF_RANGE_COLUMNS[column]}), out / build.M5_FILE)
    code = cli.main(["build", "--data-dir", str(data_dir), "--out-dir", str(out)])
    text = capsys.readouterr()
    shown = text.out + text.err
    assert code == 0
    assert shown.count(f"{build.M5_FILE} could not be read; nothing merged.") == 1
    assert "Traceback" not in shown and "OverflowError" not in shown
    built = pq.read_table(out / index.TRIPLES_FILE).to_pylist()
    assert built and built == pq.read_table(plain / index.TRIPLES_FILE).to_pylist()
