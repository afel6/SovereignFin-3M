"""Read and write the anomaly_scores table."""

from __future__ import annotations

import os
from collections.abc import Sequence

import psycopg
from psycopg.rows import dict_row

from database.queries import (
    CONNECT_TIMEOUT_SECONDS,
    TIMEOUT_MESSAGE,
    UNAVAILABLE_MESSAGE,
    DatabaseUnavailableError,
    QueryError,
    QueryTimeoutError,
    _execute,
)

MISSING_TRANSACTIONS_MESSAGE = (
    "The database does not hold these transactions; rebuild it from the same data files."
)
WRITE_FAILED_MESSAGE = "Writing anomaly scores failed."
READ_FAILED_MESSAGE = "The database query failed."
# PostgreSQL's LIMIT is a bigint; a larger k asks for every row, which this limit already gives.
LIMIT_MAX = 2**63 - 1

UPSERT_SQL = """
INSERT INTO anomaly_scores (txn_id, model_version, score, reasons, data_snapshot)
VALUES (%(txn_id)s, %(model_version)s, %(score)s, %(reasons)s, %(data_snapshot)s)
ON CONFLICT (txn_id, model_version) DO UPDATE SET
    score = EXCLUDED.score,
    reasons = EXCLUDED.reasons,
    data_snapshot = EXCLUDED.data_snapshot,
    scored_at = now()
WHERE anomaly_scores.data_snapshot <= EXCLUDED.data_snapshot
"""

TOP_SQL = """
WITH latest AS (
    SELECT model_version
    FROM anomaly_scores
    GROUP BY model_version
    ORDER BY MAX(scored_at) DESC, model_version DESC
    LIMIT 1
)
SELECT a.txn_id, c.ticker, t.vendor_id, v.vendor_name, t.amount, t.invoice_date,
       t.paid_on, a.score, a.reasons, a.model_version
FROM anomaly_scores a
JOIN latest l ON l.model_version = a.model_version
JOIN transactions t ON t.txn_id = a.txn_id
JOIN companies c ON c.company_id = t.company_id
JOIN vendors v ON v.vendor_id = t.vendor_id
WHERE %(ticker)s::text IS NULL OR c.ticker = %(ticker)s::text
ORDER BY a.score DESC, a.txn_id
LIMIT %(k)s
"""


def _connect(url: str, **kwargs: object) -> psycopg.Connection:
    # Unavailable errors drop the driver error: its text can echo the connection string,
    # password included.
    try:
        return psycopg.connect(url, connect_timeout=CONNECT_TIMEOUT_SECONDS, **kwargs)
    except psycopg.Error:
        raise DatabaseUnavailableError(UNAVAILABLE_MESSAGE) from None


def write_scores(
    owner_url: str,
    txn_ids: Sequence[int],
    scores: Sequence[float],
    reasons: Sequence[Sequence[str]],
    model_version: str,
    data_snapshot: int,
) -> int:
    """Upsert one score row per transaction in one transaction; return rows written."""
    if not len(txn_ids) == len(scores) == len(reasons):
        raise ValueError("txn_ids, scores and reasons must have the same length.")
    rows = [
        {
            "txn_id": int(txn_id),
            "model_version": model_version,
            "score": float(score),
            "reasons": list(why),
            "data_snapshot": int(data_snapshot),
        }
        for txn_id, score, why in zip(txn_ids, scores, reasons, strict=True)
    ]
    conn = _connect(owner_url)
    try:
        with conn, conn.cursor() as cur:
            cur.executemany(UPSERT_SQL, rows)
            return cur.rowcount
    except psycopg.errors.ForeignKeyViolation as exc:
        raise QueryError(MISSING_TRANSACTIONS_MESSAGE) from exc
    except psycopg.OperationalError:
        raise DatabaseUnavailableError(UNAVAILABLE_MESSAGE) from None
    except psycopg.Error as exc:
        raise QueryError(WRITE_FAILED_MESSAGE) from exc
    finally:
        conn.close()


def _storable(text: str, encoding: str) -> bool:
    """True when PostgreSQL text can hold the string: no NUL and encodable for the connection."""
    if "\x00" in text:
        return False
    try:
        text.encode(encoding)
    except UnicodeEncodeError:
        return False
    return True


def _top_params(ticker: str | None, k: int, encoding: str) -> dict:
    if ticker is not None and not _storable(ticker, encoding):
        # No stored ticker can equal it: like an unknown ticker, the query runs and returns nothing.
        return {"ticker": None, "k": 0}
    return {"ticker": ticker, "k": min(k, LIMIT_MAX)}


def _clean_reasons(row: dict) -> dict:
    return {**row, "reasons": ["" if r is None else r for r in (row["reasons"] or [])]}


def read_top(ticker: str | None, k: int) -> list[dict]:
    """Return the k highest-scoring rows of the latest model version, optionally for one ticker."""
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise DatabaseUnavailableError("DATABASE_URL is not set.")
    conn = _connect(url, row_factory=dict_row)
    try:
        conn.read_only = True
        rows = _execute(conn, TOP_SQL, _top_params(ticker, k, conn.info.encoding))
    except psycopg.errors.QueryCanceled as exc:
        raise QueryTimeoutError(TIMEOUT_MESSAGE) from exc
    except psycopg.OperationalError:
        raise DatabaseUnavailableError(UNAVAILABLE_MESSAGE) from None
    except psycopg.Error as exc:
        raise QueryError(READ_FAILED_MESSAGE) from exc
    finally:
        conn.close()
    return [_clean_reasons(row) for row in rows]
