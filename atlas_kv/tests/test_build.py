"""Tests for atlas_kv.build: the core triples made from the synthetic data and tickers.csv."""

import pyarrow.parquet as pq
import pytest

from atlas_kv import api, build
from atlas_kv.tests.build_fakes import (
    COMPANIES,
    COMPANY_HEADER,
    PAID_15_LATE,
    PAID_16_LATE,
    PAID_LATE,
    PAID_ON_TIME,
    TICKERS,
    core,
    fake_embed,
    make_data,
    of,
    txn,
    vendor,
    write_csv,
)

# --- core: operates_in_sector, supplied_by ---------------------------------------------


def test_operates_in_sector_one_per_ticker_row(tmp_path):
    """Fails if the sector triple is missed, comes from companies.csv or lacks provenance."""
    triples, _ = core(tmp_path, [])
    got = of(triples, "operates_in_sector")
    assert [(t.head, t.tail, t.ticker, t.source, t.source_id) for t in got] == [
        ("Acme Inc.", "Industrials", "ACM", "reference", "tickers.csv:ACM"),
        ("Beta Corp", "Health Care", "BET", "reference", "tickers.csv:BET"),
    ]


def test_supplied_by_once_per_distinct_pair(tmp_path):
    """Fails if a pair with several invoices gives several triples, or fields are wrong."""
    txns = [txn("1", "1", PAID_ON_TIME) for _ in range(3)] + [txn("2", "2", PAID_ON_TIME)]
    triples, _ = core(tmp_path, txns)
    got = of(triples, "supplied_by")
    assert [(t.head, t.tail, t.ticker, t.source, t.source_id) for t in got] == [
        ("Acme Inc.", "Vendor X", "ACM", "synthetic_db", "company:1|vendor:1"),
        ("Beta Corp", "Vendor Y", "BET", "synthetic_db", "company:2|vendor:2"),
    ]


def test_every_triple_has_confidence_and_extractor(tmp_path):
    """Fails if confidence is not 1.0 or the extractor is not atlas_kv.build on some triple."""
    triples, _ = core(tmp_path, [txn("1", "1", PAID_LATE)])
    assert len(triples) >= 3
    assert {(t.confidence, t.extractor) for t in triples} == {(1.0, "atlas_kv.build")}


def test_vendor_named_na_stays_a_string(tmp_path):
    """Fails if the CSV reader turns the vendor name NA into a missing value."""
    triples, _ = core(tmp_path, [txn("1", "1", PAID_ON_TIME)], vendors=[vendor("1", "NA")])
    assert [t.tail for t in of(triples, "supplied_by")] == ["NA"]


def test_clean_data_has_no_notes(tmp_path):
    """Fails if a note line is written although nothing was left out."""
    _, notes = core(tmp_path, [txn("1", "1", PAID_ON_TIME)])
    assert notes == ()


def test_numeric_vendor_name_is_left_out_with_a_note(tmp_path):
    """Fails if a numeric tail yields a triple, raises, or is dropped without a note."""
    txns = [txn("1", "1", PAID_ON_TIME), txn("1", "2", PAID_ON_TIME)]
    triples, notes = core(tmp_path, txns, vendors=[vendor("1", "1234"), vendor("2", "Vendor Y")])
    assert [t.tail for t in of(triples, "supplied_by")] == ["Vendor Y"]
    assert notes and all(isinstance(n, str) and n for n in notes)


def test_transaction_with_unknown_vendor_is_left_out_with_a_note(tmp_path):
    """Fails if a dangling vendor_id raises, makes a triple or is dropped without a note."""
    txns = [txn("1", "1", PAID_ON_TIME), txn("1", "99", PAID_ON_TIME)]
    triples, notes = core(tmp_path, txns)
    assert [t.tail for t in of(triples, "supplied_by")] == ["Vendor X"]
    assert notes


def test_transaction_with_unknown_company_is_left_out_with_a_note(tmp_path):
    """Fails if a dangling company_id raises, makes a triple or is dropped without a note."""
    triples, notes = core(tmp_path, [txn("77", "1", PAID_ON_TIME)])
    assert of(triples, "supplied_by") == []
    assert notes


# --- core: pays_late_to ----------------------------------------------------------------


def late_tails(tmp_path, txns, vendors):
    triples, _ = core(tmp_path, txns, vendors=vendors)
    return [t.tail for t in of(triples, "pays_late_to")]


def test_late_share_boundary_half_included_third_excluded(tmp_path):
    """Fails if the share test is > 0.5 (drops 2 of 4) or too loose (keeps 1 of 3)."""
    txns = [txn("1", v, p) for v, p in [("1", PAID_LATE)] * 2 + [("1", PAID_ON_TIME)] * 2]
    txns += [txn("1", v, p) for v, p in [("2", PAID_LATE)] + [("2", PAID_ON_TIME)] * 2]
    got = late_tails(tmp_path, txns, [vendor("1", "Vendor X"), vendor("2", "Vendor Y")])
    assert got == ["Vendor X"]


def test_pays_late_triple_fields(tmp_path):
    """Fails if the late triple has the wrong head, tail, source or source_id."""
    triples, _ = core(tmp_path, [txn("1", "1", PAID_LATE)])
    (t,) = of(triples, "pays_late_to")
    assert (t.head, t.tail, t.ticker, t.source, t.source_id) == (
        "Acme Inc.",
        "Vendor X",
        "ACM",
        "synthetic_db",
        "company:1|vendor:1",
    )


def test_exactly_fifteen_days_after_due_is_not_late(tmp_path):
    """Fails if the threshold is >= 15 days."""
    assert late_tails(tmp_path, [txn("1", "1", PAID_15_LATE)], [vendor("1", "Vendor X")]) == []


def test_sixteen_days_after_due_is_late(tmp_path):
    """Fails if the threshold is > 16 days, or counts calendar months."""
    got = late_tails(tmp_path, [txn("1", "1", PAID_16_LATE)], [vendor("1", "Vendor X")])
    assert got == ["Vendor X"]


def test_unpaid_invoices_count_in_denominator_never_as_late(tmp_path):
    """Fails if unpaid invoices are skipped in the count (1 of 1) or counted as late (3 of 3)."""
    txns = [txn("1", "1", PAID_LATE), txn("1", "1", ""), txn("1", "1", "")]
    assert late_tails(tmp_path, txns, [vendor("1", "Vendor X")]) == []


def test_unpaid_with_an_on_time_invoice_is_not_late(tmp_path):
    """Fails if an empty paid_on counts as late (1 of 2 would pass the share)."""
    txns = [txn("1", "1", ""), txn("1", "1", PAID_ON_TIME)]
    assert late_tails(tmp_path, txns, [vendor("1", "Vendor X")]) == []


# --- core: shares_vendor_with ----------------------------------------------------------


def shared(tmp_path, count, companies=COMPANIES):
    vendors = [vendor(str(i), f"Vendor {chr(65 + i)}") for i in range(1, count + 1)]
    txns = [txn(c[0], str(i), PAID_ON_TIME) for c in companies for i in range(1, count + 1)]
    triples, _ = core(tmp_path, txns, vendors=vendors, companies=companies)
    return of(triples, "shares_vendor_with")


def test_eight_shared_vendors_give_both_directions(tmp_path):
    """Fails if the threshold is > 8, or only one direction is written."""
    got = shared(tmp_path, 8)
    assert [(t.head, t.tail, t.source, t.source_id) for t in got] == [
        ("Acme Inc.", "Beta Corp", "synthetic_db", "company:1|company:2"),
        ("Beta Corp", "Acme Inc.", "synthetic_db", "company:2|company:1"),
    ]


def test_seven_shared_vendors_give_none(tmp_path):
    """Fails if the threshold is >= 7."""
    assert shared(tmp_path, 7) == []


def test_company_never_shares_with_itself(tmp_path):
    """Fails if the pair loop includes A == B."""
    got = shared(tmp_path, 8)
    assert got and all(t.head != t.tail for t in got)


# --- core: order and errors ------------------------------------------------------------


def test_result_sorted_by_head_relation_tail_source_id(tmp_path):
    """Fails if triples keep the input order instead of (head, relation, tail, source_id)."""
    vendors = [vendor(str(i), f"Vendor {chr(65 + i)}") for i in range(1, 9)]
    txns = [txn(c[0], str(i), PAID_LATE) for c in COMPANIES[::-1] for i in range(8, 0, -1)]
    triples, _ = core(tmp_path, txns, vendors=vendors, tickers=TICKERS[::-1])
    keys = [(t.head, t.relation.value, t.tail, t.source_id) for t in triples]
    assert len({k[1] for k in keys}) == 4
    assert keys == sorted(keys)


def test_missing_companies_csv(tmp_path):
    """Fails if a missing file raises FileNotFoundError or does not name the file."""
    data_dir, reference = make_data(tmp_path, [])
    (data_dir / "companies.csv").unlink()
    with pytest.raises(build.BuildError, match="companies.csv"):
        build.core_triples(data_dir, reference)


def test_missing_column_names_it(tmp_path):
    """Fails if a missing column raises KeyError or is not named."""
    data_dir, reference = make_data(tmp_path, [])
    header = [h for h in COMPANY_HEADER if h != "company_name"]
    write_csv(data_dir / "companies.csv", header, [["1", "ACM", "Industrials", "M"]])
    with pytest.raises(build.BuildError, match="company_name"):
        build.core_triples(data_dir, reference)


def test_bad_due_date_format(tmp_path):
    """Fails if a non-ISO date is parsed leniently or raises ValueError."""
    with pytest.raises(build.BuildError):
        core(tmp_path, [txn("1", "1", PAID_LATE, due="2023/01/05")])


def test_triple_text_format():
    """Fails if the embedded text is not head, the relation's words ('supplied by'), tail."""
    t = api.Triple(
        head="Acme Inc.",
        relation="supplied_by",
        tail="Vendor X",
        ticker=None,
        source="synthetic_db",
        source_id="x",
        confidence=1.0,
        extractor="atlas_kv.build",
    )
    assert build.triple_text(t) == "Acme Inc. supplied by Vendor X"


def test_csv_path_that_is_a_directory_is_named_not_a_csv_problem(tmp_path):
    """Fails if an unopenable companies.csv is reported as a bad CSV file."""
    data_dir, reference = make_data(tmp_path, [])
    (data_dir / "companies.csv").unlink()
    (data_dir / "companies.csv").mkdir()
    with pytest.raises(build.BuildError) as err:
        build.core_triples(data_dir, reference)
    assert "companies.csv" in str(err.value)
    assert "as a CSV file" not in str(err.value)


def test_write_failure_without_reason_never_says_none(tmp_path, monkeypatch):
    """Fails if a write error with no OS reason ends in 'None'."""
    data_dir, reference = make_data(tmp_path, [])

    def broken(*args, **kwargs):
        raise OSError("disk")

    monkeypatch.setattr(pq, "write_table", broken)
    with pytest.raises(build.BuildError) as err:
        build.build(data_dir, tmp_path / "kg", reference, tmp_path / "c.parquet", fake_embed)
    assert "None" not in str(err.value)
