"""Integration tests of the dashboard named queries against the rebuilt test database.

Expected values are computed in Python from the generated CSV rows and dash_seed's seeded scores
(the `dash_scores` fixture yields them); the cross-checks compare with anomaly_summary and
late_payments.
"""

import time
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

import psycopg
import pytest

from database import queries
from database.tests.dash_seed import (
    EXHIBIT_PARAMS,
    INTU,
    LATEST,
    MAX_LIMIT,
    QUERY_LIMIT_SECONDS,
    RAW_REASON,
    amount_sum,
    delete_scores,
    flagged_rows,
    group_by,
    kinds_of,
    month_of,
    run_query,
    seed_scores,
    seeded_score,
    seeded_scores,
    window_bounds,
)

pytestmark = pytest.mark.integration

LATE_DAYS = 15
BUCKET = 5
TOP_VENDORS = 100
COLUMNS = {
    "dash_summary": (
        "model_version scored_count flagged_count flagged_amount flagged_companies company_count "
        "txn_count total_amount first_invoice_date last_invoice_date min_score"
    ).split(),
    "dash_flag_heatmap": "ticker month flagged_count flagged_amount".split(),
    "dash_top_flags": (
        "txn_id ticker vendor_id vendor_name invoice_number invoice_date due_date paid_on amount "
        "score reasons reason_kinds total_rows"
    ).split(),
    "dash_flag_reasons": "reason_kind invoice_count flagged_amount".split(),
    "dash_company": (
        "ticker company_name sector size_tier vendor_count txn_count total_amount unpaid_count "
        "avg_days_to_pay late_count late_amount flagged_count flagged_amount first_invoice_date "
        "last_invoice_date"
    ).split(),
    "dash_spend_sector_month": "sector month txn_count total_amount".split(),
    "dash_top_vendors": (
        "vendor_id vendor_name category country company_count txn_count total_amount total_rows"
    ).split(),
    "dash_late_rate": "sector month invoice_count paid_count late_count late_rate".split(),
    "dash_days_to_pay": "days_from days_to invoice_count total_amount".split(),
}
NO_PARAMS = [name for name in COLUMNS if name not in ("dash_top_flags", "dash_company")]


def _days(later, earlier):
    return (later - earlier).days


def _is_late(row):
    return row["paid_on"] is not None and _days(row["paid_on"], row["due_date"]) > LATE_DAYS


@pytest.fixture(scope="module")
def dash_scores(built, facts):
    with psycopg.connect(built["owner"], autocommit=True) as conn:
        try:
            seed_scores(conn, facts)
            yield seeded_scores(facts)
        finally:
            delete_scores(conn)


def test_empty_scores_give_zero_flags_and_no_flag_rows(built, facts, reader_url):
    with psycopg.connect(built["owner"]) as conn:
        assert conn.execute("SELECT count(*) FROM anomaly_scores").fetchone()[0] == 0
    rows = run_query("dash_summary")
    assert len(rows) == 1
    assert list(rows[0]) == COLUMNS["dash_summary"]
    expected = {
        "model_version": None,
        "scored_count": 0,
        "flagged_count": 0,
        "flagged_amount": 0,
        "flagged_companies": 0,
        "txn_count": len(facts),
        "total_amount": amount_sum(facts),
        "company_count": len({r["ticker"] for r in facts}),
    }
    assert {k: rows[0][k] for k in expected} == expected
    assert run_query("dash_flag_heatmap") == []
    assert run_query("dash_flag_reasons") == []
    assert run_query("dash_top_flags", limit=5, ticker=None) == []
    assert run_query("dash_company", ticker=INTU)[0]["flagged_count"] == 0


def test_summary_known_values(facts, reader_url, dash_scores):
    flagged = flagged_rows(facts, dash_scores)
    rows = run_query("dash_summary")
    assert len(rows) == 1
    assert list(rows[0]) == COLUMNS["dash_summary"]
    assert rows[0] == {
        "model_version": LATEST,
        "scored_count": len(facts),
        "flagged_count": len(flagged),
        "flagged_amount": amount_sum(flagged),
        "flagged_companies": len({r["ticker"] for r in flagged}),
        "company_count": len({r["ticker"] for r in facts}),
        "txn_count": len(facts),
        "total_amount": amount_sum(facts),
        "first_invoice_date": min(r["invoice_date"] for r in facts),
        "last_invoice_date": max(r["invoice_date"] for r in facts),
        "min_score": 0.5,
    }


def test_flagged_count_matches_anomaly_summary_and_heatmap(facts, reader_url, dash_scores):
    summary = run_query("dash_summary")[0]
    total = 0
    for ticker in sorted({r["ticker"] for r in facts}):
        rows = run_query("anomaly_summary", ticker=ticker, min_score=0.5)
        total += sum(
            r["flagged_count"] for r in rows if r["model_version"] == summary["model_version"]
        )
    assert summary["flagged_count"] == total
    assert summary["flagged_count"] == sum(
        r["flagged_count"] for r in run_query("dash_flag_heatmap")
    )


def test_flag_heatmap_cells_by_event_month(facts, reader_url, dash_scores):
    rows = run_query("dash_flag_heatmap")
    assert list(rows[0]) == COLUMNS["dash_flag_heatmap"]
    cells = group_by(
        flagged_rows(facts, dash_scores), lambda r: (r["ticker"], month_of(r["event_date"]))
    )
    invoice_cells = group_by(
        flagged_rows(facts, dash_scores), lambda r: (r["ticker"], month_of(r["invoice_date"]))
    )
    assert {k: len(v) for k, v in cells.items()} != {k: len(v) for k, v in invoice_cells.items()}
    expected = {k: (len(v), amount_sum(v)) for k, v in cells.items()}
    assert {
        (r["ticker"], r["month"]): (r["flagged_count"], r["flagged_amount"]) for r in rows
    } == expected
    assert len(rows) == len(expected)
    assert [(r["ticker"], r["month"]) for r in rows] == sorted(expected)
    assert all(r["flagged_count"] > 0 for r in rows)


def _top_flag_expected(row):
    return {
        "txn_id": row["txn_id"],
        "ticker": row["ticker"],
        "vendor_id": row["vendor_id"],
        "vendor_name": row["vendor_name"],
        "invoice_number": row["invoice_number"],
        "invoice_date": row["invoice_date"],
        "due_date": row["due_date"],
        "paid_on": row["paid_on"],
        "amount": row["amount"],
        "reasons": seeded_score(row["txn_id"])[1],
        "reason_kinds": kinds_of(seeded_score(row["txn_id"])[1]),
    }


def _check_top_flag(row, expected, total):
    assert row["score"] == pytest.approx(seeded_score(expected["txn_id"])[0], abs=1e-6)
    assert row["total_rows"] == total
    wanted = _top_flag_expected(expected)
    assert {k: row[k] for k in wanted} == wanted


def test_top_flags_are_the_highest_scores_first(facts, reader_url, dash_scores):
    rows = run_query("dash_top_flags", limit=10, ticker=None)
    assert list(rows[0]) == COLUMNS["dash_top_flags"]
    flagged = flagged_rows(facts, dash_scores)
    assert [r["txn_id"] for r in rows] == [r["txn_id"] for r in flagged[:10]]
    for row, expected in zip(rows, flagged, strict=False):
        _check_top_flag(row, expected, len(flagged))


def test_top_flags_for_one_ticker(facts, reader_url, dash_scores):
    flagged = flagged_rows(facts, dash_scores, ticker=INTU)
    rows = run_query("dash_top_flags", limit=MAX_LIMIT, ticker=INTU)
    expected = flagged[:MAX_LIMIT]
    assert [r["txn_id"] for r in rows] == [r["txn_id"] for r in expected]
    assert {r["total_rows"] for r in rows} == {len(flagged)}
    assert {r["ticker"] for r in rows} == {INTU}
    assert run_query("dash_top_flags", limit=5, ticker="ZZZZ") == []


def _kinds_of(row):
    return set(kinds_of(seeded_score(row["txn_id"])[1])) or {None}


def test_flag_reasons_count_each_invoice_once_per_kind(facts, reader_url, dash_scores):
    per_kind = defaultdict(list)
    for row in flagged_rows(facts, dash_scores):
        for kind in _kinds_of(row):
            per_kind[kind].append(row)
    stated = sorted((k for k in per_kind if k is not None), key=lambda k: (-len(per_kind[k]), k))
    expected = [(k, len(per_kind[k]), amount_sum(per_kind[k])) for k in [*stated, None]]
    rows = run_query("dash_flag_reasons")
    assert list(rows[0]) == COLUMNS["dash_flag_reasons"]
    assert [(r["reason_kind"], r["invoice_count"], r["flagged_amount"]) for r in rows] == expected
    assert RAW_REASON in [r["reason_kind"] for r in rows]


def _mean_days(rows):
    paid = [_days(r["paid_on"], r["invoice_date"]) for r in rows if r["paid_on"]]
    return (Decimal(sum(paid)) / Decimal(len(paid))).quantize(Decimal("0.01"), ROUND_HALF_UP)


def _company_expected(facts, scores, companies):
    rows = [r for r in facts if r["ticker"] == INTU]
    late = [r for r in rows if _is_late(r)]
    flagged = flagged_rows(facts, scores, ticker=INTU)
    company = next(c for c in companies if c["ticker"] == INTU)
    return {
        "ticker": INTU,
        "company_name": company["company_name"],
        "sector": company["sector"],
        "size_tier": company["size_tier"],
        "vendor_count": len({r["vendor_id"] for r in rows}),
        "txn_count": len(rows),
        "total_amount": amount_sum(rows),
        "unpaid_count": sum(1 for r in rows if r["paid_on"] is None),
        "avg_days_to_pay": _mean_days(rows),
        "late_count": len(late),
        "late_amount": amount_sum(late),
        "flagged_count": len(flagged),
        "flagged_amount": amount_sum(flagged),
        "first_invoice_date": min(r["invoice_date"] for r in rows),
        "last_invoice_date": max(r["invoice_date"] for r in rows),
    }


def test_company_known_values(built, facts, reader_url, dash_scores):
    rows = run_query("dash_company", ticker=INTU)
    assert len(rows) == 1
    assert list(rows[0]) == COLUMNS["dash_company"]
    assert rows[0] == _company_expected(facts, dash_scores, built["csv"]["companies"])
    assert run_query("dash_company", ticker="ZZZZ") == []


def _late_payment_rows(ticker):
    rows = run_query(
        "late_payments",
        ticker=ticker,
        start_date=None,
        end_date=None,
        min_days_late=LATE_DAYS,
        limit=MAX_LIMIT,
    )
    assert not rows or rows[0]["total_rows"] == len(rows)
    return rows


def test_company_late_count_matches_late_payments(reader_url, dash_scores):
    late = _late_payment_rows(INTU)
    assert late
    assert run_query("dash_company", ticker=INTU)[0]["late_count"] == sum(
        r["late_count"] for r in late
    )


def test_spend_by_sector_and_month(facts, reader_url, dash_scores):
    cells = group_by(facts, lambda r: (r["sector"], month_of(r["invoice_date"])))
    expected = {k: (len(v), amount_sum(v)) for k, v in cells.items()}
    rows = run_query("dash_spend_sector_month")
    assert list(rows[0]) == COLUMNS["dash_spend_sector_month"]
    assert {
        (r["sector"], r["month"]): (r["txn_count"], r["total_amount"]) for r in rows
    } == expected
    assert [(r["sector"], r["month"]) for r in rows] == sorted(expected)


def test_top_vendors_by_spend(facts, reader_url, dash_scores):
    by_vendor = group_by(facts, lambda r: r["vendor_id"])
    ranked = sorted(by_vendor, key=lambda v: (-amount_sum(by_vendor[v]), v))[:TOP_VENDORS]
    rows = run_query("dash_top_vendors")
    assert list(rows[0]) == COLUMNS["dash_top_vendors"]
    assert [r["vendor_id"] for r in rows] == ranked
    for row in rows:
        mine = by_vendor[row["vendor_id"]]
        assert row["company_count"] == len({r["ticker"] for r in mine})
        assert row["txn_count"] == len(mine)
        assert row["total_amount"] == amount_sum(mine)
        assert row["vendor_name"] == mine[0]["vendor_name"]
    assert {r["total_rows"] for r in rows} == {len(by_vendor)}


def _late_rate(late, paid):
    return (
        (Decimal(late) / Decimal(paid)).quantize(Decimal("0.0001"), ROUND_HALF_UP) if paid else None
    )


def test_late_rate_by_sector_and_month(facts, reader_url, dash_scores):
    expected = {}
    for key, rows in group_by(facts, lambda r: (r["sector"], month_of(r["invoice_date"]))).items():
        paid = sum(1 for r in rows if r["paid_on"])
        late = sum(1 for r in rows if _is_late(r))
        expected[key] = (len(rows), paid, late, _late_rate(late, paid))
    rows = run_query("dash_late_rate")
    assert list(rows[0]) == COLUMNS["dash_late_rate"]
    got = {
        (r["sector"], r["month"]): (
            r["invoice_count"],
            r["paid_count"],
            r["late_count"],
            r["late_rate"],
        )
        for r in rows
    }
    assert got == expected
    assert [(r["sector"], r["month"]) for r in rows] == sorted(expected)


def test_late_rate_late_counts_match_late_payments(facts, reader_url, dash_scores):
    tickers = group_by({r["ticker"]: r for r in facts}.values(), lambda r: r["sector"])
    sector_late = defaultdict(int)
    for row in run_query("dash_late_rate"):
        sector_late[row["sector"]] += row["late_count"]
    for sector, members in tickers.items():
        total = sum(r["late_count"] for m in members for r in _late_payment_rows(m["ticker"]))
        assert sector_late[sector] == total


def test_days_to_pay_buckets(facts, reader_url, dash_scores):
    paid = [r for r in facts if r["paid_on"]]
    buckets = group_by(paid, lambda r: _days(r["paid_on"], r["invoice_date"]) // BUCKET * BUCKET)
    expected = {k: (k + BUCKET - 1, len(v), amount_sum(v)) for k, v in buckets.items()}
    rows = run_query("dash_days_to_pay")
    assert list(rows[0]) == COLUMNS["dash_days_to_pay"]
    got = {r["days_from"]: (r["days_to"], r["invoice_count"], r["total_amount"]) for r in rows}
    assert got == expected
    assert [r["days_from"] for r in rows] == sorted(expected)
    assert sum(r["invoice_count"] for r in rows) == len(paid)


TIMED = [(name, {}) for name in NO_PARAMS] + [
    ("dash_top_flags", {"limit": MAX_LIMIT, "ticker": None}),
    ("dash_top_flags", {"limit": MAX_LIMIT, "ticker": None, "kind": "split_payment"}),
    ("dash_company", {"ticker": INTU}),
    ("dash_flag_windows", window_bounds()),
    ("dash_exhibit", EXHIBIT_PARAMS),
]
TIMED_IDS = [name + ("_by_kind" if "kind" in params else "") for name, params in TIMED]


@pytest.mark.parametrize(("name", "params"), TIMED, ids=TIMED_IDS)
def test_each_query_answers_within_the_limit(reader_url, dash_scores, name, params):
    started = time.monotonic()
    rows = queries.run_named(name, params)
    assert time.monotonic() - started < QUERY_LIMIT_SECONDS
    assert rows
