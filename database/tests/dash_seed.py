"""Shared facts and score seeding of the dashboard integration tests (full-size test database).

Every generated invoice gets a latest-version score `flag_h(txn_id) / SCORE_MODULUS` and the reasons
`REASON_SETS[txn_id % len(REASON_SETS)]`; the first OLDER_COUNT invoices also get an older version.
"""

from collections import defaultdict
from datetime import date
from decimal import Decimal

from database import queries

LATEST, OLDER = "dash-latest", "dash-older"
OLDER_COUNT = 1000
SCORE_MODULUS, SCORE_MULTIPLIER = 1000, 37
FLAG_H = 500
FLAG_SCORE = 0.5
MAX_LIMIT = 500
INTU = "INTU"
QUERY_LIMIT_SECONDS = 5
RAW_REASON = "A reason in another wording"
WEEKEND_REASON = "Paid on a weekend"
SPLIT_REASON = (
    "3 other invoices from this vendor within 3 days just under the 10,000 approval threshold"
)
REASON_SETS = [
    [],
    [WEEKEND_REASON],
    ["Amount is 14.2x the median of recent invoices from this vendor"],
    ["Same amount as an invoice from this vendor 12 days earlier", WEEKEND_REASON],
    [
        "New vendor (onboarded 5 days before the invoice) with an amount at or above the "
        "company's 99th percentile"
    ],
    [SPLIT_REASON],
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
REASON_KIND = {
    reason: kind
    for reasons, kinds in zip(REASON_SETS, KINDS, strict=True)
    for reason, kind in zip(reasons, kinds, strict=True)
}
SCORE_TYPES = ["int8", "text", "float4", "text[]", "int8"]
COPY_SCORES = (
    "COPY anomaly_scores (txn_id, model_version, score, reasons, data_snapshot) FROM STDIN"
)


def run_query(name, **params):
    return queries.run_named(name, params)


def month_of(day):
    return date(day.year, day.month, 1)


def amount_sum(rows):
    return sum((r["amount"] for r in rows), Decimal(0))


def group_by(rows, key):
    groups = defaultdict(list)
    for row in rows:
        groups[key(row)].append(row)
    return groups


def flag_h(txn_id):
    return (txn_id * SCORE_MULTIPLIER) % SCORE_MODULUS


def kinds_of(reasons):
    """The reason kinds the dashboard queries give for a stored reasons list, in order."""
    return [REASON_KIND[reason] for reason in reasons]


def _fact(row, company, vendor):
    txn_id = int(row["txn_id"])
    paid = date.fromisoformat(row["paid_on"]) if row["paid_on"] else None
    invoice_date = date.fromisoformat(row["invoice_date"])
    return {
        "txn_id": txn_id,
        "ticker": company["ticker"],
        "company_name": company["company_name"],
        "sector": company["sector"],
        "vendor_id": int(row["vendor_id"]),
        "vendor_name": vendor["vendor_name"],
        "invoice_number": row["invoice_number"],
        "invoice_date": invoice_date,
        "due_date": date.fromisoformat(row["due_date"]),
        "paid_on": paid,
        "event_date": paid or invoice_date,
        "amount": Decimal(row["amount"]),
        "h": flag_h(txn_id),
    }


def build_facts(csv_tables):
    """One dict per generated invoice, joined to its company and vendor."""
    companies = {c["company_id"]: c for c in csv_tables["companies"]}
    vendors = {v["vendor_id"]: v for v in csv_tables["vendors"]}
    return [
        _fact(r, companies[r["company_id"]], vendors[r["vendor_id"]])
        for r in csv_tables["transactions"]
    ]


def flagged_rows(facts, ticker=None):
    rows = [r for r in facts if r["h"] >= FLAG_H and ticker in (None, r["ticker"])]
    return sorted(rows, key=lambda r: (-r["h"], r["txn_id"]))


def seed_scores(conn, facts):
    """Write the latest and older versions; the older one is dated a day earlier."""
    ids = sorted(r["txn_id"] for r in facts)
    with conn.cursor().copy(COPY_SCORES) as copy:
        copy.set_types(SCORE_TYPES)
        for r in facts:
            reasons = REASON_SETS[r["txn_id"] % len(REASON_SETS)]
            copy.write_row((r["txn_id"], LATEST, r["h"] / SCORE_MODULUS, reasons, 1))
        for txn_id in ids[:OLDER_COUNT]:
            copy.write_row((txn_id, OLDER, 1.0, [WEEKEND_REASON], 1))
    conn.execute(
        "UPDATE anomaly_scores SET scored_at = now() - interval '1 day' WHERE model_version = %s",
        (OLDER,),
    )


def delete_scores(conn):
    conn.execute("DELETE FROM anomaly_scores WHERE model_version = ANY(%s)", ([LATEST, OLDER],))
