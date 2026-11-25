"""Tests for atlas_kv.build: merging the extracted 10-K triples and the written files."""

import json
import os

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from atlas_kv import build, index
from atlas_kv.api import KG_MISMATCH, KGNotBuiltError
from atlas_kv.tests.build_fakes import (
    PAID_LATE,
    TRIPLE_SCHEMA,
    fake_embed,
    make_data,
    triple_row,
    txn,
    vendor,
)

# --- m5_triples ------------------------------------------------------------------------


def m5_row(i=0, **kw):
    base = {
        "head": "Acme Inc.",
        "tail": f"Vendor {chr(65 + i)}",
        "source_id": f"s{i}",
        "confidence": 0.9,
        "extractor": "m5",
    }
    return triple_row(**{**base, **kw})


def write_m5(path, rows):
    pq.write_table(pa.Table.from_pylist(rows, schema=TRIPLE_SCHEMA), path)


def write_cleaned(path, rows):
    schema = pa.schema(
        [("row_id", pa.string()), ("company_name", pa.string()), ("context", pa.string())]
    )
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), path)


CLEANED_ROW = {
    "row_id": "0001-abc",
    "company_name": "Acme Inc.",
    "context": "We depend on Cloud Computing providers.",
}


def tenk_row(**kw):
    return m5_row(
        relation="uses_technology",
        tail="cloud computing",
        source="tenk",
        source_id="0001-abc",
        **kw,
    )


def test_m5_absent_file(tmp_path):
    """Fails if an absent file raises or returns rows."""
    rows, note = build.m5_triples(tmp_path / "none.parquet", tmp_path / "none2.parquet")
    assert rows == []
    assert isinstance(note, str) and note


def test_m5_valid_rows_merged_with_count_note(tmp_path):
    """Fails if valid synthetic_db rows are dropped, altered or the count is not in the note."""
    path = tmp_path / "t.parquet"
    write_m5(path, [m5_row(0), m5_row(1, ticker=None), m5_row(2)])
    rows, note = build.m5_triples(path, tmp_path / "no_cleaned.parquet")
    assert [(t.tail, t.ticker, t.confidence, t.extractor) for t in rows] == [
        ("Vendor A", "ACM", 0.9, "m5"),
        ("Vendor B", None, 0.9, "m5"),
        ("Vendor C", "ACM", 0.9, "m5"),
    ]
    assert "3" in note


@pytest.mark.parametrize("bad", [{"tail": "1,000"}, {"relation": "revenue_of"}])
def test_m5_one_invalid_row_rejects_all_and_names_it(tmp_path, bad):
    """Fails if bad rows are filtered out singly, or the note omits the row index."""
    path = tmp_path / "t.parquet"
    write_m5(path, [m5_row(i) if i != 7 else m5_row(i, **bad) for i in range(10)])
    rows, note = build.m5_triples(path, tmp_path / "c.parquet")
    assert rows == []
    assert "7" in note


def test_m5_valid_tenk_row_kept(tmp_path):
    """Fails if a tenk row whose tail is in the casefolded context is rejected."""
    path, cleaned = tmp_path / "t.parquet", tmp_path / "c.parquet"
    write_m5(path, [tenk_row()])
    write_cleaned(cleaned, [CLEANED_ROW])
    rows, _ = build.m5_triples(path, cleaned)
    assert [(t.tail, t.source) for t in rows] == [("cloud computing", "tenk")]


def test_m5_tenk_tail_not_in_context_skipped(tmp_path):
    """Fails if the tail is not checked against the cleaned context of its source_id."""
    path, cleaned = tmp_path / "t.parquet", tmp_path / "c.parquet"
    write_m5(path, [tenk_row()])
    write_cleaned(cleaned, [{**CLEANED_ROW, "context": "Nothing relevant here."}])
    rows, note = build.m5_triples(path, cleaned)
    assert rows == [] and note


def test_m5_tenk_source_id_unknown_skipped(tmp_path):
    """Fails if a source_id missing from the cleaned file is accepted."""
    path, cleaned = tmp_path / "t.parquet", tmp_path / "c.parquet"
    write_m5(path, [tenk_row()])
    write_cleaned(cleaned, [{**CLEANED_ROW, "row_id": "0002-zzz"}])
    assert build.m5_triples(path, cleaned)[0] == []


def test_m5_tenk_head_must_be_company_name(tmp_path):
    """Fails if the head is not compared with the company_name of the cleaned row."""
    path, cleaned = tmp_path / "t.parquet", tmp_path / "c.parquet"
    write_m5(path, [tenk_row()])
    write_cleaned(cleaned, [{**CLEANED_ROW, "company_name": "Other Corp"}])
    assert build.m5_triples(path, cleaned)[0] == []


def test_m5_tenk_rows_without_cleaned_file_skipped(tmp_path):
    """Fails if a missing cleaned file raises or lets tenk rows through unchecked."""
    path = tmp_path / "t.parquet"
    write_m5(path, [tenk_row()])
    rows, note = build.m5_triples(path, tmp_path / "missing.parquet")
    assert rows == [] and note


# --- build -----------------------------------------------------------------------------


def run_build(tmp_path, txns=None, m5=None, cleaned=None, vendors=None, out_dir=None):
    data_dir, reference = make_data(
        tmp_path, txns if txns is not None else [txn("1", "1", PAID_LATE)], vendors=vendors
    )
    out_dir = out_dir or tmp_path / "out" / "kg"
    out_dir.mkdir(parents=True, exist_ok=True)
    if m5 is not None:
        write_m5(out_dir / build.M5_FILE, m5)
    fake_embed.calls.clear()
    report = build.build(
        data_dir, out_dir, reference, cleaned or tmp_path / "cleaned.parquet", embed=fake_embed
    )
    return report, out_dir


def named(name):
    return [vendor("1", name), vendor("2", "Vendor Y")]


def test_build_writes_core_and_merged_files_in_order(tmp_path):
    """Fails if core_triples holds M5 rows, or M5 rows are not appended after the core."""
    report, out = run_build(tmp_path, m5=[m5_row(0)])
    core_rows = pq.read_table(out / index.CORE_FILE).to_pylist()
    all_rows = pq.read_table(out / index.TRIPLES_FILE).to_pylist()
    assert len(core_rows) == report.core
    assert all(r["extractor"] == "atlas_kv.build" for r in core_rows)
    assert all_rows[: len(core_rows)] == core_rows
    assert [r["extractor"] for r in all_rows[len(core_rows) :]] == ["m5"]


def test_build_writes_matching_fingerprint(tmp_path):
    """Fails if the build writes no fingerprint, or one that differs from the files it wrote."""
    _, out = run_build(tmp_path)
    expected = index.fingerprint(
        (out / index.TRIPLES_FILE).read_bytes(), np.load(out / index.VECTORS_FILE)
    )
    assert json.loads((out / index.FINGERPRINT_FILE).read_text(encoding="utf-8")) == expected
    assert index.load_index(out).heads


@pytest.mark.parametrize("failing_call", [2, 3, 4])
def test_interrupted_rebuild_is_a_mismatch(tmp_path, monkeypatch, failing_call):
    """Fails if a rebuild stopped after moving some files serves a mix of old and new files."""
    out = tmp_path / "kg"
    first = run_build(tmp_path, out_dir=out, vendors=named("Vendor X"))[0]
    served = index.load_index(out).tails
    assert first.total == len(served)
    other = tmp_path / "other"
    assert run_build(tmp_path, out_dir=other, vendors=named("Vendor Qaa"))[0].total == first.total
    assert index.load_index(other).tails != served
    real_replace, calls = os.replace, []

    def flaky(src, dst):
        calls.append(dst)
        if len(calls) == failing_call:
            raise OSError("disk full")
        real_replace(src, dst)

    monkeypatch.setattr(build.os, "replace", flaky)
    with pytest.raises(build.BuildError):
        run_build(tmp_path, out_dir=out, vendors=named("Vendor Qaa"))[0]
    with pytest.raises(KGNotBuiltError) as err:
        index.load_index(out)
    assert str(err.value) == KG_MISMATCH


def test_rebuild_failing_on_the_first_move_keeps_the_old_files(tmp_path, monkeypatch):
    """Fails if a rebuild that moved nothing damages the files of the earlier build."""
    out = tmp_path / "kg"
    first = run_build(tmp_path, out_dir=out, vendors=named("Vendor X"))[0]
    served = index.load_index(out).tails
    assert first.total == len(served)

    def refuse(src, dst):
        raise OSError("locked")

    monkeypatch.setattr(build.os, "replace", refuse)
    with pytest.raises(build.BuildError):
        run_build(tmp_path, out_dir=out, vendors=named("Vendor Qaa"))[0]
    assert index.load_index(out).tails == served
    assert "Vendor X" in served and "Vendor Qaa" not in served


def test_build_report_counts(tmp_path):
    """Fails if the report miscounts core, relations, merged or total."""
    report, out = run_build(tmp_path, m5=[m5_row(0), m5_row(1)])
    assert {k: v for k, v in report.by_relation.items() if v} == {
        "operates_in_sector": 2,
        "supplied_by": 1,
        "pays_late_to": 1,
    }
    assert report.core == 4
    assert report.merged == 2
    assert report.total == 6
    assert pq.read_table(out / index.TRIPLES_FILE).num_rows == 6


def test_build_report_without_m5(tmp_path):
    """Fails if merged is not 0 when triples_10k.parquet is absent, or no note says so."""
    report, out = run_build(tmp_path)
    assert (report.merged, report.total) == (0, report.core)
    assert report.notes
    assert (
        pq.read_table(out / index.TRIPLES_FILE).to_pylist()
        == pq.read_table(out / index.CORE_FILE).to_pylist()
    )


def test_build_vectors_aligned_float32(tmp_path):
    """Fails if vectors are not float32, not (rows, dim), or row i is not embed(text of row i)."""
    _, out = run_build(tmp_path, m5=[m5_row(0)])
    rows = pq.read_table(out / index.TRIPLES_FILE).to_pylist()
    vectors = np.load(out / index.VECTORS_FILE)
    assert vectors.dtype == np.float32
    assert vectors.shape == (len(rows), 3)
    for r, v in zip(rows, vectors, strict=True):
        text = f"{r['head']} {r['relation']} {r['tail']}"
        assert v.tolist() == fake_embed([text])[0]


def test_build_keeps_null_ticker_and_types(tmp_path):
    """Fails if a null ticker becomes the string 'None' or '' in the parquet."""
    _, out = run_build(tmp_path, m5=[m5_row(0, ticker=None)])
    rows = pq.read_table(out / index.TRIPLES_FILE).to_pylist()
    assert rows[-1]["ticker"] is None
    assert isinstance(rows[0]["confidence"], float)


def test_build_creates_missing_out_dir(tmp_path):
    """Fails if a missing out_dir raises instead of being created."""
    data_dir, reference = make_data(tmp_path, [txn("1", "1", PAID_LATE)])
    out = tmp_path / "a" / "b"
    build.build(data_dir, out, reference, tmp_path / "c.parquet", embed=fake_embed)
    assert (out / index.TRIPLES_FILE).is_file()
    assert (out / index.VECTORS_FILE).is_file()


def test_build_out_dir_is_a_file(tmp_path):
    """Fails if an unwritable out_dir leaks OSError instead of BuildError."""
    data_dir, reference = make_data(tmp_path, [])
    target = tmp_path / "afile"
    target.write_text("x", encoding="utf-8")
    with pytest.raises(build.BuildError):
        build.build(data_dir, target, reference, tmp_path / "c.parquet", embed=fake_embed)


def test_m5_first_bad_row_in_file_order_is_named(tmp_path):
    """Fails if a numeric-tail row after a failing tenk row is reported instead of the first."""
    write_cleaned(tmp_path / "c.parquet", [CLEANED_ROW])
    path = tmp_path / "t.parquet"
    write_m5(path, [{**tenk_row(), "tail": "not in text"}, m5_row(1, tail="42")])
    triples, note = build.m5_triples(path, tmp_path / "c.parquet")
    assert triples == []
    assert "row 0" in note
