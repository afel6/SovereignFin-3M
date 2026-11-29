"""Dashboard shapes: panels, fixed shapes, company detail, results tables, knowledge graph."""

import csv
import dataclasses
import datetime
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import atlas_kv.index
import verify
from atlas_kv.tests.build_fakes import TRIPLE_SCHEMA, triple_row
from orchestrator.dashboard import shapes
from orchestrator.tests.test_dashboard_redflags import redflag_rows

ROOT = Path(__file__).resolve().parents[2]
TICKERS_CSV = ROOT / "data_pipeline" / "reference" / "tickers.csv"
ROW_FOR = {
    "dash_summary": {"model_version": "m1", "scored_count": 5, "min_score": 0.5},
    "dash_company": {"ticker": "AAPL", "total_amount": Decimal("12.50")},
    "dash_top_vendors": {"vendor_id": 7, "vendor_name": "Ünï Vendor"},
}


def rows_for(name, params):
    """Fixture rows keyed by query name, with psycopg-style values."""
    if name in ("dash_exhibit", "dash_flag_windows"):
        return redflag_rows(name, params)
    return [{"name": name, **ROW_FOR.get(name, {}), "month": datetime.date(2023, 1, 1)}]


def expected_panel(query, params):
    """The panel the spec describes for rows_for: JSON-safe values, dates as text."""
    row = {"name": query, **ROW_FOR.get(query, {}), "month": "2023-01-01"}
    for key, value in row.items():
        if isinstance(value, Decimal):
            row[key] = float(value)
    return {"query": query, "params": params, "rows": [row]}


@pytest.fixture
def db(fake_engines):
    """Fake run_named answering rows_for."""
    fake_engines.returns["run_named"] = rows_for
    return fake_engines


def test_panel_values_are_json_safe(db):
    """Catches unconverted Decimal, date, NaN or list values, or a bool sent as text."""
    row = {
        "d": Decimal("1.50"),
        "nan": Decimal("NaN"),
        "day": datetime.date(2023, 2, 3),
        "ts": datetime.datetime(2023, 2, 3, 4, 5, 6),
        "n": 7,
        "s": " ünï x ",
        "none": None,
        "reasons": ["a; b", "c"],
        "f": 0.25,
        "flag": True,
    }
    db.returns["run_named"] = lambda name, params: [row]
    out = shapes._panel("dash_company", {"ticker": "AAPL"})
    assert db.calls[0][1] == ("dash_company", {"ticker": "AAPL"})
    assert out == {
        "query": "dash_company",
        "params": {"ticker": "AAPL", "min_score": 0.5, "min_days_late": 15},
        "rows": [
            {
                "d": 1.5,
                "nan": None,
                "day": "2023-02-03",
                "ts": "2023-02-03T04:05:06",
                "n": 7,
                "s": " ünï x ",
                "none": None,
                "reasons": ["a; b", "c"],
                "f": 0.25,
                "flag": True,
            }
        ],
    }
    assert isinstance(out["rows"][0]["n"], int)


def test_summary_shape(db):
    """Fails if summary is not one dash_summary panel under totals with its flag score."""
    totals = expected_panel("dash_summary", {"min_score": 0.5})
    assert shapes.build_shape("summary") == {"totals": totals}
    assert [(c[0], c[1]) for c in db.calls] == [("run_named", ("dash_summary", {}))]


def test_data_shape(db):
    """Catches a mismatched panel key, a fixed bind left out of params or sent by the caller."""
    names = {
        "spend_sector_month": ("dash_spend_sector_month", {}),
        "top_vendors": ("dash_top_vendors", {"limit": 100}),
        "late_rate": ("dash_late_rate", {"min_days_late": 15}),
        "days_to_pay": ("dash_days_to_pay", {"bucket_days": 5}),
    }
    shape = shapes.build_shape("data")
    assert shape == {k: expected_panel(q, params) for k, (q, params) in names.items()}
    assert shape["late_rate"]["params"] == {"min_days_late": 15}
    assert shape["days_to_pay"]["params"] == {"bucket_days": 5}
    assert [c[1] for c in db.calls] == [(q, {}) for q, _ in names.values()]


def test_build_shape_rejects_unknown_name_and_params(db):
    """Fails if an unknown name is not a ValueError or a parameter is not a TypeError."""
    with pytest.raises(ValueError):
        shapes.build_shape("nope")
    with pytest.raises(TypeError):
        shapes.build_shape("summary", ticker="AAPL")


def test_build_company_calls_and_shape(db):
    """Catches wrong query parameters (limits, dates, min_days_late) for a company."""
    out = shapes.build_company("MSFT")
    unb = {"ticker": "MSFT", "start_date": None, "end_date": None}
    late = {**unb, "min_days_late": 15, "limit": 10}
    assert [c[1] for c in db.calls] == [
        ("dash_company", {"ticker": "MSFT"}),
        ("dash_top_flags", {"limit": 10, "ticker": "MSFT"}),
        ("late_payments", late),
        ("vendor_payments", {**unb, "limit": 10}),
    ]
    company = {"ticker": "MSFT", "min_score": 0.5, "min_days_late": 15}
    assert out == {
        "ticker": "MSFT",
        "company": expected_panel("dash_company", company),
        "top_flags": expected_panel(
            "dash_top_flags", {"limit": 10, "ticker": "MSFT", "min_score": 0.5}
        ),
        "late_payments": expected_panel("late_payments", late),
        "vendors": expected_panel("vendor_payments", {**unb, "limit": 10}),
    }


def test_known_tickers_match_reference_csv():
    """Fails if known_tickers is unsorted or differs from the reference ticker list."""
    with TICKERS_CSV.open(encoding="utf-8", newline="") as handle:
        expected = sorted(r["ticker"] for r in csv.DictReader(handle))
    assert list(shapes.known_tickers()) == expected


def test_results_claims_equal_verify():
    """Catches results numbers that differ from verify.py claims or lose the pending flag."""
    expected = [dataclasses.asdict(c) | {"pending": False} for c in verify.CLAIMS]
    expected += [dataclasses.asdict(c) | {"pending": True} for c in verify.PENDING_CLAIMS]
    assert shapes.build_shape("results")["claims"] == expected


def test_results_real_tables():
    """Catches tables from files outside RESULTS_FILES or a wrong Main results header."""
    tables = shapes.build_shape("results")["tables"]
    assert tables
    assert {t["source"] for t in tables} <= set(shapes.RESULTS_FILES)
    main = next(t for t in tables if t["title"] == "Main results")
    assert main["source"] == "evaluation/rdl/results.md"
    assert main["columns"] == [
        "Model",
        "val AUPRC",
        "test AUPRC",
        "test ROC-AUC",
        "test recall@0.5%/month",
    ]


@pytest.fixture
def md_root(tmp_path, monkeypatch):
    """A tmp ROOT with RESULTS_FILES set to the files a test writes."""
    monkeypatch.setattr(shapes, "ROOT", tmp_path)

    def put(files):
        for name, text in files.items():
            (tmp_path / name).write_text(text, encoding="utf-8", newline="\n")
        monkeypatch.setattr(shapes, "RESULTS_FILES", tuple(files))

    return put


def test_tables_parse_titles_cells_and_order(md_root):
    """Catches a parser that mistitles tables, alters cell text or splits an escaped pipe."""
    md_root(
        {
            "a.md": "# Top\n\n## First\n\ntext\n\n| h1 | h2 |\n|---|---|\n"
            "| **x** | <b>y</b> |\n| [link](http://example.com) | a \\| b |\n\n"
            "### Second\n| c |\n|:-:|\n| 1 |\n| 2 |\n",
            "b.md": "# Only text\nno table\n",
        }
    )
    tables = shapes.build_shape("results")["tables"]
    assert tables == [
        {
            "source": "a.md",
            "title": "First",
            "columns": ["h1", "h2"],
            "rows": [["**x**", "<b>y</b>"], ["[link](http://example.com)", "a \\| b"]],
        },
        {"source": "a.md", "title": "Second", "columns": ["c"], "rows": [["1"], ["2"]]},
    ]


def test_tables_empty_for_file_without_table(md_root):
    """Fails if a file with no table gives anything but an empty list."""
    md_root({"c.md": "# Title\njust text | with a pipe\n"})
    assert shapes.build_shape("results")["tables"] == []


def write_triples(path, rows):
    """Write a triples parquet with the build's schema."""
    pq.write_table(pa.Table.from_pylist(rows, schema=TRIPLE_SCHEMA), path)


@pytest.fixture
def kg_dir(tmp_path, monkeypatch):
    """KG_DIR pointed at an empty tmp folder."""
    monkeypatch.setattr(atlas_kv.index, "KG_DIR", tmp_path)
    return tmp_path


def test_kg_nodes_and_edges(kg_dir):
    """Catches wrong node ids, ordering, sector field, kept relations or edge sort."""
    rows = [
        triple_row(head="Beta", relation="supplied_by", tail="Acme", source_id="s2"),
        triple_row(head="Acme", relation="supplied_by", tail="Zed", source_id="s1"),
        triple_row(head="Acme", relation="operates_in_sector", tail="Tech", source_id="s3"),
        triple_row(head="Acme", relation="pays_late_to", tail="Zed", source_id="s4"),
        triple_row(head="Beta", relation="shares_vendor_with", tail="Acme", source_id="s5"),
        triple_row(head="Beta", relation="headquartered_in", tail="Paris", source_id="s6"),
        triple_row(head="Beta", relation="operates_in_sector", tail="Health", source_id="s7"),
    ]
    write_triples(kg_dir / "kg_triples.parquet", rows)
    out = shapes.build_shape("kg")
    assert out["nodes"] == [
        {"id": "c0", "label": "Acme", "type": "company", "sector": "Tech"},
        {"id": "c1", "label": "Beta", "type": "company", "sector": "Health"},
        {"id": "v0", "label": "Acme", "type": "vendor"},
        {"id": "v1", "label": "Zed", "type": "vendor"},
        {"id": "s0", "label": "Health", "type": "sector"},
        {"id": "s1", "label": "Tech", "type": "sector"},
    ]
    assert out["edges"] == [
        {"source": "c0", "target": "s1", "relation": "operates_in_sector", "source_ref": "s3"},
        {"source": "c0", "target": "v1", "relation": "pays_late_to", "source_ref": "s4"},
        {"source": "c0", "target": "v1", "relation": "supplied_by", "source_ref": "s1"},
        {"source": "c1", "target": "s0", "relation": "operates_in_sector", "source_ref": "s7"},
        {"source": "c1", "target": "c0", "relation": "shares_vendor_with", "source_ref": "s5"},
        {"source": "c1", "target": "v0", "relation": "supplied_by", "source_ref": "s2"},
    ]


def test_kg_company_without_sector_triple_has_no_sector(kg_dir):
    """Fails if a company node carries a sector although no operates_in_sector triple exists."""
    write_triples(kg_dir / "kg_triples.parquet", [triple_row()])
    nodes = shapes.build_shape("kg")["nodes"]
    assert nodes[0] == {"id": "c0", "label": "Acme", "type": "company"}


def test_kg_missing_file(kg_dir):
    """Fails if a missing triples file is not KGUnavailableError."""
    with pytest.raises(shapes.KGUnavailableError):
        shapes.build_shape("kg")


def test_kg_garbage_file(kg_dir):
    """Fails if a damaged triples file escapes as a raw parquet error."""
    (kg_dir / "kg_triples.parquet").write_bytes(b"\x00garbage\xff" * 20)
    with pytest.raises(shapes.KGUnavailableError):
        shapes.build_shape("kg")


def test_kg_null_head(kg_dir):
    """Fails if a null head is not KGUnavailableError."""
    write_triples(kg_dir / "kg_triples.parquet", [triple_row(head=None)])
    with pytest.raises(shapes.KGUnavailableError):
        shapes.build_shape("kg")


def test_snapshot_equals_shapes(db, kg_dir, monkeypatch):
    """Catches a snapshot that differs from the live shapes, misses companies or stamps."""
    write_triples(kg_dir / "kg_triples.parquet", [triple_row()])
    monkeypatch.setattr(shapes, "_now", lambda: "2026-01-01T00:00:00+00:00")
    monkeypatch.setattr(shapes, "_code_version", lambda: "abc123")
    snap = shapes.build_snapshot()
    expected = {name: shapes.build_shape(name) for name in shapes.SHAPE_NAMES}
    expected["companies"] = {t: shapes.build_company(t) for t in shapes.known_tickers()}
    expected["generated_at"] = "2026-01-01T00:00:00+00:00"
    expected["code_version"] = "abc123"
    assert snap == expected
