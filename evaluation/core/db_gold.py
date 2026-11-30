"""Gold answers for database questions, computed with this module's own read-only SQL."""

from __future__ import annotations

import os
import random
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass

import psycopg

from evaluation.core.questions import SEED, Question

CONNECT_TIMEOUT_S = 5
LATE_DAYS = 15
N_SQL_COMPANIES = 3
N_ANOMALY_COMPANIES = 5
YEAR_START = "2023-01-01"
YEAR_END = "2023-12-31"

NO_DATABASE_URL = "No database address is configured."
DB_FAILED = "The database could not be read."
NO_SCORES = "The database holds no anomaly scores."
DB_CHANGED = "The database changed since the questions were sampled. Sample again."
TOO_FEW_COMPANIES = "Too few companies have the data needed for the database questions."

_LATEST_VERSION_SQL = """
SELECT model_version, MAX(data_snapshot) AS data_snapshot
FROM anomaly_scores
GROUP BY model_version
ORDER BY MAX(scored_at) DESC, model_version DESC
LIMIT 1
"""
_COMPANIES_SQL = """
SELECT c.ticker, c.company_name
FROM companies c
WHERE EXISTS (SELECT 1 FROM transactions t WHERE t.company_id = c.company_id)
ORDER BY c.ticker
"""
_TOTALS_SQL = """
SELECT COUNT(DISTINCT t.vendor_id), COUNT(*) FILTER (WHERE t.paid_on IS NULL),
       COALESCE(SUM(t.amount), 0)
FROM transactions t JOIN companies c ON c.company_id = t.company_id
WHERE c.ticker = %(ticker)s
"""
_LARGEST_SQL = """
WITH year_txns AS (
    SELECT t.txn_id, t.amount
    FROM transactions t JOIN companies c ON c.company_id = t.company_id
    WHERE c.ticker = %(ticker)s AND t.invoice_date BETWEEN %(start)s AND %(end)s
)
SELECT txn_id, amount FROM year_txns
WHERE amount = (SELECT MAX(amount) FROM year_txns)
ORDER BY txn_id
"""
_LATE_SQL = """
SELECT DISTINCT t.vendor_id
FROM transactions t JOIN companies c ON c.company_id = t.company_id
WHERE c.ticker = %(ticker)s AND t.invoice_date BETWEEN %(start)s AND %(end)s
  AND t.paid_on - t.due_date > %(late)s AND t.vendor_id IS NOT NULL
ORDER BY t.vendor_id
"""
_TOP_ANOMALY_SQL = """
WITH latest AS (
    SELECT model_version FROM anomaly_scores
    GROUP BY model_version ORDER BY MAX(scored_at) DESC, model_version DESC LIMIT 1
),
company_scores AS (
    SELECT s.txn_id, t.amount, s.score
    FROM anomaly_scores s
    JOIN latest l ON l.model_version = s.model_version
    JOIN transactions t ON t.txn_id = s.txn_id
    JOIN companies c ON c.company_id = t.company_id
    WHERE c.ticker = %(ticker)s
)
SELECT txn_id, amount FROM company_scores
WHERE score = (SELECT MAX(score) FROM company_scores)
"""

_SQL_TEMPLATES = (
    ("vendors", "How many vendors does {name} have?"),
    ("unpaid", "How many unpaid invoices does {name} have?"),
    ("spend", "What is the total spend of {name} across all invoices?"),
    ("largest", "What were the 5 largest invoices of {name} dated in 2023?"),
    (
        "late",
        "Which vendors did {name} pay late, more than 15 days after the due date, "
        "on invoices dated in 2023?",
    ),
)
_ANOMALY_TEMPLATES = (
    "What are the top 5 anomalies for {name}?",
    "Which 5 transactions of {name} look most suspicious?",
    "What are the 5 biggest red flags in the payments of {name}?",
)


@dataclass(frozen=True)
class CompanyFacts:
    """Database facts about one company, used as gold values."""

    ticker: str
    name: str
    vendor_count: int
    unpaid_count: int
    total_spend: float
    largest_amount: float | None
    largest_ids: tuple[str, ...]
    late_vendor_ids: tuple[int, ...]
    top_anomaly_ids: tuple[str, ...]
    top_anomaly_amount: float | None


@contextmanager
def _db_errors() -> Iterator[None]:
    try:
        yield
    except psycopg.Error as error:
        raise ValueError(DB_FAILED) from error


def connect() -> psycopg.Connection:
    """Open a read-only connection using DATABASE_URL."""
    url = os.environ.get("DATABASE_URL", "")
    if not url:
        raise ValueError(NO_DATABASE_URL)
    with _db_errors():
        conn = psycopg.connect(url, connect_timeout=CONNECT_TIMEOUT_S)
        conn.read_only = True
    return conn


def snapshot_tag(conn: psycopg.Connection) -> str:
    """Return "<model_version>@<data_snapshot>" of the latest scoring run."""
    with _db_errors():
        row = conn.execute(_LATEST_VERSION_SQL).fetchone()
    if row is None:
        raise ValueError(NO_SCORES)
    return f"{row[0]}@{row[1]}"


def check_snapshot(conn: psycopg.Connection, questions: Sequence[Question]) -> None:
    """Raise when a database question was sampled from an older snapshot."""
    tags = {q.db_snapshot for q in questions if q.db_snapshot}
    if tags and tags != {snapshot_tag(conn)}:
        raise ValueError(DB_CHANGED)


def fetch_companies(conn: psycopg.Connection) -> list[tuple[str, str]]:
    """Return (ticker, company name) of companies that have transactions."""
    with _db_errors():
        rows = conn.execute(_COMPANIES_SQL).fetchall()
    return [(str(r[0]), str(r[1])) for r in rows]


def _id_order(txn_id: str) -> tuple[int, str]:
    return (int(txn_id), txn_id) if txn_id.isdigit() else (-1, txn_id)


def fetch_facts(conn: psycopg.Connection, ticker: str, name: str) -> CompanyFacts:
    """Compute the gold facts of one company."""
    params = {"ticker": ticker, "start": YEAR_START, "end": YEAR_END, "late": LATE_DAYS}
    with _db_errors():
        vendors, unpaid, spend = conn.execute(_TOTALS_SQL, params).fetchone()
        largest = conn.execute(_LARGEST_SQL, params).fetchall()
        late = conn.execute(_LATE_SQL, params).fetchall()
        top = conn.execute(_TOP_ANOMALY_SQL, params).fetchall()
    top_ids = tuple(sorted((str(r[0]) for r in top), key=_id_order))
    return CompanyFacts(
        ticker=ticker,
        name=name,
        vendor_count=int(vendors),
        unpaid_count=int(unpaid),
        total_spend=float(spend),
        largest_amount=float(largest[0][1]) if largest else None,
        largest_ids=tuple(str(r[0]) for r in largest),
        late_vendor_ids=tuple(int(r[0]) for r in late),
        top_anomaly_ids=top_ids,
        top_anomaly_amount=float(top[0][1]) if len(top) == 1 else None,
    )


def eligible_sql(facts: CompanyFacts) -> bool:
    """True when the company has largest invoices and late vendors."""
    return bool(facts.largest_ids) and bool(facts.late_vendor_ids)


def eligible_anomaly(facts: CompanyFacts) -> bool:
    """True when the company has at least one anomaly score."""
    return bool(facts.top_anomaly_ids)


def _question(
    facts: CompanyFacts,
    tag: str,
    kind: str,
    key: str,
    text: str,
    number: float | None,
    ids: tuple[str, ...],
    answer: str,
    source: str,
) -> Question:
    return Question(
        id=f"{kind}-{key}-{facts.ticker}",
        kind=kind,
        question=text.format(name=facts.name),
        ticker=facts.ticker,
        gold_answer=answer,
        gold_number=number,
        gold_ids=ids,
        source=source,
        db_snapshot=tag,
    )


GoldTuple = tuple[float | None, tuple[str, ...], str, str]


def sql_golds(facts: CompanyFacts) -> dict[str, GoldTuple]:
    """Return (number, ids, answer sentence, source) of each database intent."""
    t, n = facts.ticker, facts.name
    overview = (f"company_overview:{t}",)
    late_ids = tuple(f"late_payments:{t}:{v}" for v in facts.late_vendor_ids)
    top_ids = tuple(f"top_transactions:{i}" for i in facts.largest_ids)
    vendors = ", ".join(str(v) for v in facts.late_vendor_ids)
    golds = {
        "vendors": (
            float(facts.vendor_count),
            overview,
            f"{n} has {facts.vendor_count} vendors.",
            "distinct vendors on the company's transactions",
        ),
        "unpaid": (
            float(facts.unpaid_count),
            overview,
            f"{n} has {facts.unpaid_count} unpaid invoices.",
            "transactions without a payment date",
        ),
        "spend": (
            facts.total_spend,
            overview,
            f"The total spend of {n} is {facts.total_spend}.",
            "sum of all transaction amounts",
        ),
        "largest": (
            facts.largest_amount,
            top_ids,
            f"The largest invoice of {n} dated in 2023 is {facts.largest_amount}.",
            "largest 2023 invoice amount",
        ),
        "late": (
            None,
            late_ids,
            f"{n} paid vendors {vendors} late in 2023.",
            "vendors paid more than 15 days after the due date in 2023",
        ),
    }
    return golds


def sql_questions(facts: CompanyFacts, tag: str) -> list[Question]:
    """Build the five database questions of one company."""
    golds = sql_golds(facts)
    return [
        _question(facts, tag, "sql", key, text, *golds[key][:3], golds[key][3])
        for key, text in _SQL_TEMPLATES
    ]


def anomaly_gold(facts: CompanyFacts) -> GoldTuple:
    """Return (number, ids, answer sentence, source) of the anomaly intent."""
    ids = facts.top_anomaly_ids
    if len(ids) == 1:
        answer = (
            f"The top anomaly of {facts.name} is transaction {ids[0]}, "
            f"with amount {facts.top_anomaly_amount}."
        )
    else:
        answer = (
            f"{len(ids)} transactions share the top anomaly score of {facts.name}; "
            f"one of them is {ids[0]}."
        )
    source = "highest anomaly score of the latest model version"
    return facts.top_anomaly_amount, ids, answer, source


def anomaly_questions(facts: CompanyFacts, tag: str) -> list[Question]:
    """Build the three anomaly questions of one company."""
    if not facts.top_anomaly_ids:
        return []
    number, ids, answer, source = anomaly_gold(facts)
    return [
        _question(facts, tag, "anomaly", str(i), text, number, ids, answer, source)
        for i, text in enumerate(_ANOMALY_TEMPLATES, start=1)
    ]


def build_db_questions(conn: psycopg.Connection, seed: int = SEED) -> list[Question]:
    """Pick eligible companies in seeded random order and build their questions."""
    tag = snapshot_tag(conn)
    companies = fetch_companies(conn)
    random.Random(seed).shuffle(companies)
    sql_facts: list[CompanyFacts] = []
    anomaly_facts: list[CompanyFacts] = []
    for ticker, name in companies:
        if len(sql_facts) >= N_SQL_COMPANIES and len(anomaly_facts) >= N_ANOMALY_COMPANIES:
            break
        facts = fetch_facts(conn, ticker, name)
        if len(sql_facts) < N_SQL_COMPANIES and eligible_sql(facts):
            sql_facts.append(facts)
        if len(anomaly_facts) < N_ANOMALY_COMPANIES and eligible_anomaly(facts):
            anomaly_facts.append(facts)
    if len(sql_facts) < N_SQL_COMPANIES or len(anomaly_facts) < N_ANOMALY_COMPANIES:
        raise ValueError(TOO_FEW_COMPANIES)
    out = [q for f in sql_facts for q in sql_questions(f, tag)]
    return out + [q for f in anomaly_facts for q in anomaly_questions(f, tag)]
