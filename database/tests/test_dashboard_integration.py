"""Integration tests of the dashboard named queries against the rebuilt test database.

Expected values are computed in Python from the generated CSV rows and the seeding formula of
the `dash_scores` fixture; the cross-checks compare with anomaly_summary and late_payments.
"""

import time
from collections import defaultdict
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

import psycopg
import pytest

from database import queries

pytestmark = pytest.mark.integration

LATEST, OLDER = "dash-latest", "dash-older"
OLDER_COUNT = 1000
SCORE_MODULUS, SCORE_MULTIPLIER = 1000, 37
FLAG_H = 500
LATE_DAYS = 15
BUCKET = 5
TOP_VENDORS = 100
MAX_LIMIT = 500
INTU = "INTU"
QUERY_LIMIT_SECONDS = 5
RAW_REASON = "A reason in another wording"
REASON_SETS = [
    [],
    ["Paid on a weekend"],
    ["Amount is 14.2x the median of recent invoices from this vendor"],
    ["Same amount as an invoice from this vendor 12 days earlier", "Paid on a weekend"],
    [
        "New vendor (onboarded 5 days before the invoice) with an amount at or above the "
        "company's 99th percentile"
    ],
    ["3 other invoices from this vendor within 3 days just under the 10,000 approval threshold"],
    [RAW_REASON],
    [None],
]
KINDS = [
    [],
    ["weekend_payment"],
    ["amount_spike"],
    ["duplicate_invoice", "weekend_payment"],
    ["new_vendor_large"],
    ["split_payment"],
    [RAW_REASON],
    [None],
]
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


def _run(name, **params):
    return queries.run_named(name, params)


def _month(day):
    return date(day.year, day.month, 1)


def _days(later, earlier):
    return (later - earlier).days


def _is_late(row):
    return row["paid_on"] is not None and _days(row["paid_on"], row["due_date"]) > LATE_DAYS


def _flag_h(txn_id):
    return (txn_id * SCORE_MULTIPLIER) % SCORE_MODULUS


def _total(rows):
    return sum((r["amount"] for r in rows), Decimal(0))


def _group(rows, key):
    groups = defaultdict(list)
    for row in rows:
        groups[key(row)].append(row)
    return groups


@pytest.fixture(scope="module")
def facts(built):
    companies = {c["company_id"]: c for c in built["csv"]["companies"]}
    vendors = {v["vendor_id"]: v for v in built["csv"]["vendors"]}
    result = []
    for r in built["csv"]["transactions"]:
        company, vendor = companies[r["company_id"]], vendors[r["vendor_id"]]
        txn_id = int(r["txn_id"])
        paid = r["paid_on"]
        result.append(
            {
                "txn_id": txn_id,
                "ticker": company["ticker"],
                "sector": company["sector"],
                "vendor_id": int(r["vendor_id"]),
                "vendor_name": vendor["vendor_name"],
                "invoice_number": r["invoice_number"],
                "invoice_date": date.fromisoformat(r["invoice_date"]),
                "due_date": date.fromisoformat(r["due_date"]),
                "paid_on": date.fromisoformat(paid) if paid else None,
                "amount": Decimal(r["amount"]),
                "h": _flag_h(txn_id),
            }
        )
    return result


def _flagged(facts, ticker=None):
    rows = [r for r in facts if r["h"] >= FLAG_H and ticker in (None, r["ticker"])]
    return sorted(rows, key=lambda r: (-r["h"], r["txn_id"]))


def _seed(conn, facts):
    ids = sorted(r["txn_id"] for r in facts)
    types = ["int8", "text", "float4", "text[]", "int8"]
    with conn.cursor().copy(
        "COPY anomaly_scores (txn_id, model_version, score, reasons, data_snapshot) FROM STDIN"
    ) as copy:
        copy.set_types(types)
        for r in facts:
            reasons = REASON_SETS[r["txn_id"] % len(REASON_SETS)]
            copy.write_row((r["txn_id"], LATEST, r["h"] / SCORE_MODULUS, reasons, 1))
        for txn_id in ids[:OLDER_COUNT]:
            copy.write_row((txn_id, OLDER, 1.0, ["Paid on a weekend"], 1))
    conn.execute(
        "UPDATE anomaly_scores SET scored_at = now() - interval '1 day' WHERE model_version = %s",
        (OLDER,),
    )


@pytest.fixture(scope="module")
def dash_scores(built, facts):
    with psycopg.connect(built["owner"], autocommit=True) as conn:
        try:
            _seed(conn, facts)
            yield
        finally:
            conn.execute(
                "DELETE FROM anomaly_scores WHERE model_version = ANY(%s)", ([LATEST, OLDER],)
            )


def test_empty_scores_give_zero_flags_and_no_flag_rows(built, facts, reader_url):
    with psycopg.connect(built["owner"]) as conn:
        assert conn.execute("SELECT count(*) FROM anomaly_scores").fetchone()[0] == 0
    rows = _run("dash_summary")
    assert len(rows) == 1
    assert list(rows[0]) == COLUMNS["dash_summary"]
    expected = {
        "model_version": None,
        "scored_count": 0,
        "flagged_count": 0,
        "flagged_amount": 0,
        "flagged_companies": 0,
        "txn_count": len(facts),
        "total_amount": _total(facts),
        "company_count": len({r["ticker"] for r in facts}),
    }
    assert {k: rows[0][k] for k in expected} == expected
    assert _run("dash_flag_heatmap") == []
    assert _run("dash_flag_reasons") == []
    assert _run("dash_top_flags", limit=5, ticker=None) == []
    assert _run("dash_company", ticker=INTU)[0]["flagged_count"] == 0


def test_summary_known_values(facts, reader_url, dash_scores):
    flagged = _flagged(facts)
    rows = _run("dash_summary")
    assert len(rows) == 1
    assert list(rows[0]) == COLUMNS["dash_summary"]
    assert rows[0] == {
        "model_version": LATEST,
        "scored_count": len(facts),
        "flagged_count": len(flagged),
        "flagged_amount": _total(flagged),
        "flagged_companies": len({r["ticker"] for r in flagged}),
        "company_count": len({r["ticker"] for r in facts}),
        "txn_count": len(facts),
        "total_amount": _total(facts),
        "first_invoice_date": min(r["invoice_date"] for r in facts),
        "last_invoice_date": max(r["invoice_date"] for r in facts),
        "min_score": 0.5,
    }


def test_flagged_count_matches_anomaly_summary_and_heatmap(facts, reader_url, dash_scores):
    summary = _run("dash_summary")[0]
    total = 0
    for ticker in sorted({r["ticker"] for r in facts}):
        rows = _run("anomaly_summary", ticker=ticker, min_score=0.5)
        total += sum(
            r["flagged_count"] for r in rows if r["model_version"] == summary["model_version"]
        )
    assert summary["flagged_count"] == total
    assert summary["flagged_count"] == sum(r["flagged_count"] for r in _run("dash_flag_heatmap"))


def test_flag_heatmap_cells(facts, reader_url, dash_scores):
    rows = _run("dash_flag_heatmap")
    assert list(rows[0]) == COLUMNS["dash_flag_heatmap"]
    cells = _group(_flagged(facts), lambda r: (r["ticker"], _month(r["invoice_date"])))
    expected = {k: (len(v), _total(v)) for k, v in cells.items()}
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
        "reasons": REASON_SETS[row["txn_id"] % len(REASON_SETS)],
        "reason_kinds": KINDS[row["txn_id"] % len(REASON_SETS)],
    }


def _check_top_flag(row, expected, total):
    assert row["score"] == pytest.approx(expected["h"] / SCORE_MODULUS, abs=1e-6)
    assert row["total_rows"] == total
    wanted = _top_flag_expected(expected)
    assert {k: row[k] for k in wanted} == wanted


def test_top_flags_are_the_highest_scores_first(facts, reader_url, dash_scores):
    rows = _run("dash_top_flags", limit=10, ticker=None)
    assert list(rows[0]) == COLUMNS["dash_top_flags"]
    flagged = _flagged(facts)
    assert [r["txn_id"] for r in rows] == [r["txn_id"] for r in flagged[:10]]
    for row, expected in zip(rows, flagged, strict=False):
        _check_top_flag(row, expected, len(flagged))


def test_top_flags_for_one_ticker(facts, reader_url, dash_scores):
    flagged = _flagged(facts, INTU)
    rows = _run("dash_top_flags", limit=MAX_LIMIT, ticker=INTU)
    expected = flagged[:MAX_LIMIT]
    assert [r["txn_id"] for r in rows] == [r["txn_id"] for r in expected]
    assert {r["total_rows"] for r in rows} == {len(flagged)}
    assert {r["ticker"] for r in rows} == {INTU}
    assert _run("dash_top_flags", limit=5, ticker="ZZZZ") == []


def _kinds_of(row):
    return set(KINDS[row["txn_id"] % len(REASON_SETS)]) or {None}


def test_flag_reasons_count_each_invoice_once_per_kind(facts, reader_url, dash_scores):
    per_kind = defaultdict(list)
    for row in _flagged(facts):
        for kind in _kinds_of(row):
            per_kind[kind].append(row)
    stated = sorted((k for k in per_kind if k is not None), key=lambda k: (-len(per_kind[k]), k))
    expected = [(k, len(per_kind[k]), _total(per_kind[k])) for k in [*stated, None]]
    rows = _run("dash_flag_reasons")
    assert list(rows[0]) == COLUMNS["dash_flag_reasons"]
    assert [(r["reason_kind"], r["invoice_count"], r["flagged_amount"]) for r in rows] == expected
    assert RAW_REASON in [r["reason_kind"] for r in rows]


def _mean_days(rows):
    paid = [_days(r["paid_on"], r["invoice_date"]) for r in rows if r["paid_on"]]
    return (Decimal(sum(paid)) / Decimal(len(paid))).quantize(Decimal("0.01"), ROUND_HALF_UP)


def _company_expected(facts, companies):
    rows = [r for r in facts if r["ticker"] == INTU]
    late = [r for r in rows if _is_late(r)]
    flagged = _flagged(facts, INTU)
    company = next(c for c in companies if c["ticker"] == INTU)
    return {
        "ticker": INTU,
        "company_name": company["company_name"],
        "sector": company["sector"],
        "size_tier": company["size_tier"],
        "vendor_count": len({r["vendor_id"] for r in rows}),
        "txn_count": len(rows),
        "total_amount": _total(rows),
        "unpaid_count": sum(1 for r in rows if r["paid_on"] is None),
        "avg_days_to_pay": _mean_days(rows),
        "late_count": len(late),
        "late_amount": _total(late),
        "flagged_count": len(flagged),
        "flagged_amount": _total(flagged),
        "first_invoice_date": min(r["invoice_date"] for r in rows),
        "last_invoice_date": max(r["invoice_date"] for r in rows),
    }


def test_company_known_values(built, facts, reader_url, dash_scores):
    rows = _run("dash_company", ticker=INTU)
    assert len(rows) == 1
    assert list(rows[0]) == COLUMNS["dash_company"]
    assert rows[0] == _company_expected(facts, built["csv"]["companies"])
    assert _run("dash_company", ticker="ZZZZ") == []


def _late_payment_rows(ticker):
    rows = _run(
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
    assert _run("dash_company", ticker=INTU)[0]["late_count"] == sum(r["late_count"] for r in late)


def test_spend_by_sector_and_month(facts, reader_url, dash_scores):
    cells = _group(facts, lambda r: (r["sector"], _month(r["invoice_date"])))
    expected = {k: (len(v), _total(v)) for k, v in cells.items()}
    rows = _run("dash_spend_sector_month")
    assert list(rows[0]) == COLUMNS["dash_spend_sector_month"]
    assert {
        (r["sector"], r["month"]): (r["txn_count"], r["total_amount"]) for r in rows
    } == expected
    assert [(r["sector"], r["month"]) for r in rows] == sorted(expected)


def test_top_vendors_by_spend(facts, reader_url, dash_scores):
    by_vendor = _group(facts, lambda r: r["vendor_id"])
    ranked = sorted(by_vendor, key=lambda v: (-_total(by_vendor[v]), v))[:TOP_VENDORS]
    rows = _run("dash_top_vendors")
    assert list(rows[0]) == COLUMNS["dash_top_vendors"]
    assert [r["vendor_id"] for r in rows] == ranked
    for row in rows:
        mine = by_vendor[row["vendor_id"]]
        assert row["company_count"] == len({r["ticker"] for r in mine})
        assert row["txn_count"] == len(mine)
        assert row["total_amount"] == _total(mine)
        assert row["vendor_name"] == mine[0]["vendor_name"]
    assert {r["total_rows"] for r in rows} == {len(by_vendor)}


def _late_rate(late, paid):
    return (
        (Decimal(late) / Decimal(paid)).quantize(Decimal("0.0001"), ROUND_HALF_UP) if paid else None
    )


def test_late_rate_by_sector_and_month(facts, reader_url, dash_scores):
    expected = {}
    for key, rows in _group(facts, lambda r: (r["sector"], _month(r["invoice_date"]))).items():
        paid = sum(1 for r in rows if r["paid_on"])
        late = sum(1 for r in rows if _is_late(r))
        expected[key] = (len(rows), paid, late, _late_rate(late, paid))
    rows = _run("dash_late_rate")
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
    tickers = _group({r["ticker"]: r for r in facts}.values(), lambda r: r["sector"])
    sector_late = defaultdict(int)
    for row in _run("dash_late_rate"):
        sector_late[row["sector"]] += row["late_count"]
    for sector, members in tickers.items():
        total = sum(r["late_count"] for m in members for r in _late_payment_rows(m["ticker"]))
        assert sector_late[sector] == total


def test_days_to_pay_buckets(facts, reader_url, dash_scores):
    paid = [r for r in facts if r["paid_on"]]
    buckets = _group(paid, lambda r: _days(r["paid_on"], r["invoice_date"]) // BUCKET * BUCKET)
    expected = {k: (k + BUCKET - 1, len(v), _total(v)) for k, v in buckets.items()}
    rows = _run("dash_days_to_pay")
    assert list(rows[0]) == COLUMNS["dash_days_to_pay"]
    got = {r["days_from"]: (r["days_to"], r["invoice_count"], r["total_amount"]) for r in rows}
    assert got == expected
    assert [r["days_from"] for r in rows] == sorted(expected)
    assert sum(r["invoice_count"] for r in rows) == len(paid)


TIMED = [(name, {}) for name in NO_PARAMS] + [
    ("dash_top_flags", {"limit": MAX_LIMIT, "ticker": None}),
    ("dash_company", {"ticker": INTU}),
]


@pytest.mark.parametrize(("name", "params"), TIMED, ids=[t[0] for t in TIMED])
def test_each_query_answers_within_the_limit(reader_url, dash_scores, name, params):
    started = time.monotonic()
    rows = queries.run_named(name, params)
    assert time.monotonic() - started < QUERY_LIMIT_SECONDS
    assert rows
