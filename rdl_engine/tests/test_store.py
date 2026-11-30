"""Tests for rdl_engine/store.py: the score upsert and the top-anomalies read (no database)."""

import contextlib
import re
import traceback
import types

import psycopg
import pytest
from psycopg import errors

from database.queries import DatabaseUnavailableError, QueryError, QueryTimeoutError
from rdl_engine import store

SECRET = "pass" + "word123"
URL = "postgresql://owner:" + SECRET + "@host:5432/db"
PLACEHOLDER = re.compile(r"%\((\w+)\)s")
WRITE_KEYS = {"txn_id", "model_version", "score", "reasons", "data_snapshot"}
REBUILD_MESSAGE = (
    "The database does not hold these transactions; rebuild it from the same data files."
)
UNAVAILABLE = "The database is unavailable."
WRITE_FAILED = "Writing anomaly scores failed."
CONNECT_TIMEOUT = 5
SNAPSHOT = 1_700_000_000
BIG_ID = 2**60


def traceback_text(error: BaseException) -> str:
    return "".join(traceback.format_exception(error))


def squash(text: str) -> str:
    return " ".join(text.split())


class FakeCursor:
    def __init__(self, conn):
        self.conn = conn
        self.rowcount = -1

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def executemany(self, sql, rows):
        if self.conn.fail is not None:
            raise self.conn.fail
        self.conn.calls.append((sql, list(rows)))
        self.rowcount = self.conn.rowcount


class FakeWriteConn:
    def __init__(self, rowcount=0, fail=None):
        self.calls = []
        self.rowcount = rowcount
        self.fail = fail
        self.committed = False
        self.closed = False

    def cursor(self, *args, **kwargs):
        return FakeCursor(self)

    def commit(self):
        self.committed = True

    def rollback(self):
        return None

    def close(self):
        self.closed = True

    @contextlib.contextmanager
    def transaction(self):
        yield self
        self.committed = True

    def __enter__(self):
        return self

    def __exit__(self, exc_type, *rest):
        if exc_type is None:
            self.committed = True
        self.closed = True
        return False


class FakeResult:
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return self.rows


class FakeReadConn:
    def __init__(self, rows=(), error=None):
        self.rows = list(rows)
        self.error = error
        self.executed = []
        self.read_only = False
        self.closed = False
        self.info = types.SimpleNamespace(encoding="utf-8")

    def execute(self, sql, params=None):
        self.executed.append((sql, params))
        if self.error is not None:
            raise self.error
        return FakeResult(self.rows)

    def cancel_safe(self):
        return None

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.closed = True
        return False


BIGINT_MAX = 2**63 - 1
TOP_KEYS = (
    "txn_id",
    "ticker",
    "vendor_id",
    "vendor_name",
    "amount",
    "invoice_date",
    "score",
    "reasons",
    "model_version",
)


def top_row(txn_id, ticker):
    values = (txn_id, ticker, 1, "Vendor", 10.0, "2024-01-01", 1.0 / txn_id, [], "m1")
    return dict(zip(TOP_KEYS, values, strict=True))


TOP_ROWS = [top_row(1, "AAA"), top_row(2, "BBB"), top_row(3, "AAA")]


class PostgresLikeReadConn(FakeReadConn):
    """Behaves like psycopg and PostgreSQL for TOP_SQL: text checks, bigint LIMIT, filter."""

    def execute(self, sql, params=None):
        self.executed.append((sql, params))
        for value in params.values():
            if isinstance(value, str):
                if "\x00" in value:
                    raise psycopg.DataError(
                        "PostgreSQL text fields cannot contain NUL (0x00) bytes"
                    )
                value.encode(self.info.encoding)
        if params["k"] > BIGINT_MAX:
            raise errors.NumericValueOutOfRange("bigint out of range")
        if self.error is not None:
            raise self.error
        ticker = params["ticker"]
        rows = [r for r in self.rows if ticker is None or r["ticker"] == ticker]
        return FakeResult(rows[: params["k"]])


def patch_connect(monkeypatch, conn=None, error=None):
    seen = []

    def connect(url, **kwargs):
        seen.append((url, kwargs))
        if error is not None:
            raise error
        return conn

    monkeypatch.setattr(store.psycopg, "connect", connect)
    return seen


def write(conn_url=URL, ids=(1, 2), scores=(0.5, 0.25), reasons=(["a"], [])):
    return store.write_scores(conn_url, list(ids), list(scores), list(reasons), "m1", SNAPSHOT)


# SQL text


def test_upsert_sql_uses_only_the_five_named_placeholders():
    """Fails if a value is formatted into the text or a placeholder is positional."""
    assert set(PLACEHOLDER.findall(store.UPSERT_SQL)) == WRITE_KEYS
    assert "%s" not in store.UPSERT_SQL
    assert PLACEHOLDER.sub("", store.UPSERT_SQL).count("%") == 0


def test_upsert_values_hold_no_literals():
    """Fails if VALUES carries a literal number or quoted string next to the placeholders."""
    values = re.search(r"VALUES\s*\((.*?)\)\s*ON CONFLICT", store.UPSERT_SQL, re.DOTALL)
    assert values is not None
    assert re.fullmatch(r"[\s,]*", PLACEHOLDER.sub("", values.group(1)))


def test_upsert_sql_conflict_clause_and_snapshot_guard():
    """Fails if a newer data_snapshot can be overwritten by an older write or the key differs."""
    text = squash(store.UPSERT_SQL)
    assert "ON CONFLICT (txn_id, model_version) DO UPDATE" in text
    assert "WHERE anomaly_scores.data_snapshot <= EXCLUDED.data_snapshot" in text
    assert "data_snapshot = EXCLUDED.data_snapshot" in text


def test_top_sql_params_are_ticker_and_k_only():
    """Fails if the read takes other parameters or formats a value into the text."""
    assert set(PLACEHOLDER.findall(store.TOP_SQL)) == {"ticker", "k"}
    assert "%s" not in store.TOP_SQL


# write_scores


def test_write_scores_one_executemany_with_exact_rows(monkeypatch):
    """Fails if rows are written one by one, mix up values or the transaction is not committed."""
    conn = FakeWriteConn(rowcount=2)
    seen = patch_connect(monkeypatch, conn)
    result = write(ids=(BIG_ID, 7), scores=(0.75, 0.125), reasons=(["x", "y"], []))
    assert result == 2
    assert len(conn.calls) == 1
    sql, rows = conn.calls[0]
    assert sql == store.UPSERT_SQL
    assert rows == [
        {
            "txn_id": BIG_ID,
            "model_version": "m1",
            "score": 0.75,
            "reasons": ["x", "y"],
            "data_snapshot": SNAPSHOT,
        },
        {
            "txn_id": 7,
            "model_version": "m1",
            "score": 0.125,
            "reasons": [],
            "data_snapshot": SNAPSHOT,
        },
    ]
    assert conn.committed
    assert conn.closed
    assert seen[0][0] == URL
    assert seen[0][1]["connect_timeout"] == CONNECT_TIMEOUT


def test_write_scores_returns_rowcount_not_row_count(monkeypatch):
    """Fails if the return value is len(rows) instead of the rows really written."""
    patch_connect(monkeypatch, FakeWriteConn(rowcount=0))
    assert write() == 0


@pytest.mark.parametrize(
    ("ids", "scores", "reasons"),
    [((1, 2), (0.5,), (["a"], ["b"])), ((1,), (0.5,), (["a"], ["b"])), ((1, 2), (0.5, 0.1), ([],))],
    ids=["short-scores", "short-ids", "short-reasons"],
)
def test_write_scores_length_mismatch_is_value_error(monkeypatch, ids, scores, reasons):
    """Fails if sequences of different length are zipped silently."""
    conn = FakeWriteConn()
    patch_connect(monkeypatch, conn)
    with pytest.raises(ValueError):
        write(ids=ids, scores=scores, reasons=reasons)
    assert conn.calls == []


def test_write_scores_connect_failure_leaks_nothing(monkeypatch):
    """Fails if the unavailable error repeats the driver text with the URL and password."""
    patch_connect(monkeypatch, error=psycopg.OperationalError("could not connect to " + URL))
    with pytest.raises(DatabaseUnavailableError) as exc:
        write()
    assert str(exc.value) == UNAVAILABLE
    assert SECRET not in traceback_text(exc.value)
    assert exc.value.__cause__ is None


def test_write_scores_foreign_key_violation_asks_for_rebuild(monkeypatch):
    """Fails if an unknown transaction id gives a generic or leaking error."""
    conn = FakeWriteConn(fail=errors.ForeignKeyViolation("key detail " + URL))
    patch_connect(monkeypatch, conn)
    with pytest.raises(QueryError) as exc:
        write()
    assert str(exc.value) == REBUILD_MESSAGE
    assert conn.closed


def test_write_scores_operational_error_is_unavailable(monkeypatch):
    """Fails if a lost connection during the write is reported as a failed write."""
    patch_connect(monkeypatch, FakeWriteConn(fail=psycopg.OperationalError("lost " + URL)))
    with pytest.raises(DatabaseUnavailableError) as exc:
        write()
    assert str(exc.value) == UNAVAILABLE
    assert SECRET not in traceback_text(exc.value)


def test_write_scores_other_database_error_is_query_error(monkeypatch):
    """Fails if another database error escapes raw or is mapped to the rebuild message."""
    patch_connect(monkeypatch, FakeWriteConn(fail=errors.DataError("bad " + URL)))
    with pytest.raises(QueryError) as exc:
        write()
    assert type(exc.value) is QueryError
    assert str(exc.value) == WRITE_FAILED


# read_top


@pytest.mark.parametrize("value", [None, ""], ids=["unset", "empty"])
def test_read_top_requires_database_url(monkeypatch, value):
    """Fails if a missing or empty DATABASE_URL tries to connect or gives another message."""
    if value is None:
        monkeypatch.delenv("DATABASE_URL", raising=False)
    else:
        monkeypatch.setenv("DATABASE_URL", value)
    seen = patch_connect(monkeypatch, FakeReadConn())
    with pytest.raises(DatabaseUnavailableError) as exc:
        store.read_top(None, 3)
    assert str(exc.value) == "DATABASE_URL is not set."
    assert seen == []


def test_read_top_blank_reason_elements_and_all_rows_kept(monkeypatch):
    """Fails if NULL reason elements stay None, or a row with no reasons is dropped."""
    monkeypatch.setenv("DATABASE_URL", URL)
    rows = [
        {"txn_id": BIG_ID, "score": 0.9, "reasons": ["a", None, "b"]},
        {"txn_id": 2, "score": 0.5, "reasons": [None]},
        {"txn_id": 3, "score": 0.1, "reasons": []},
    ]
    conn = FakeReadConn(rows)
    patch_connect(monkeypatch, conn)
    result = store.read_top("AAA", 3)
    assert [r["txn_id"] for r in result] == [BIG_ID, 2, 3]
    assert [r["reasons"] for r in result] == [["a", "", "b"], [""], []]
    assert [r["score"] for r in result] == [0.9, 0.5, 0.1]
    assert conn.closed


@pytest.mark.parametrize(("ticker", "k"), [("AAA", 3), (None, 0)])
def test_read_top_passes_named_params(monkeypatch, ticker, k):
    """Fails if the ticker or limit is formatted into the SQL or the key names differ."""
    monkeypatch.setenv("DATABASE_URL", URL)
    conn = FakeReadConn()
    patch_connect(monkeypatch, conn)
    assert store.read_top(ticker, k) == []
    assert conn.executed == [(store.TOP_SQL, {"ticker": ticker, "k": k})]


def test_read_top_connects_read_only_with_timeout(monkeypatch):
    """Fails if the reader URL is not used, or the connect has no timeout."""
    monkeypatch.setenv("DATABASE_URL", URL)
    seen = patch_connect(monkeypatch, FakeReadConn())
    store.read_top(None, 1)
    assert seen[0][0] == URL
    assert seen[0][1]["connect_timeout"] == CONNECT_TIMEOUT


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (errors.QueryCanceled("canceled " + URL), QueryTimeoutError),
        (psycopg.OperationalError("lost " + URL), DatabaseUnavailableError),
        (errors.DataError("bad " + URL), QueryError),
    ],
    ids=["canceled", "operational", "other"],
)
def test_read_top_maps_database_errors(monkeypatch, error, expected):
    """Fails if a cancelled statement is called unavailable (it is a subclass of the
    operational error) or a driver message with the URL reaches the caller."""
    monkeypatch.setenv("DATABASE_URL", URL)
    conn = FakeReadConn(error=error)
    patch_connect(monkeypatch, conn)
    with pytest.raises(QueryError) as exc:
        store.read_top(None, 1)
    assert type(exc.value) is expected
    assert SECRET not in str(exc.value)
    assert conn.closed


def test_read_top_connect_failure_is_unavailable(monkeypatch):
    """Fails if a connect failure leaks the driver message."""
    monkeypatch.setenv("DATABASE_URL", URL)
    patch_connect(monkeypatch, error=psycopg.OperationalError("refused " + URL))
    with pytest.raises(DatabaseUnavailableError) as exc:
        store.read_top(None, 1)
    assert SECRET not in traceback_text(exc.value)
    assert exc.value.__cause__ is None


def test_read_top_lost_connection_traceback_leaks_nothing(monkeypatch):
    """Fails if the unavailable error chains the driver error, whose text holds the password."""
    monkeypatch.setenv("DATABASE_URL", URL)
    patch_connect(monkeypatch, FakeReadConn(error=psycopg.OperationalError("lost " + URL)))
    with pytest.raises(DatabaseUnavailableError) as exc:
        store.read_top(None, 1)
    assert SECRET not in traceback_text(exc.value)


# tickers PostgreSQL text cannot hold

UNHOLDABLE_TICKERS = ["A\x00AA", "AAA\ud800"]
UNHOLDABLE_IDS = ["nul", "lone-surrogate"]


@pytest.mark.parametrize("ticker", UNHOLDABLE_TICKERS, ids=UNHOLDABLE_IDS)
def test_read_top_unholdable_ticker_is_unknown_and_empty(monkeypatch, ticker):
    """Fails if the ticker is stripped or ignored, or raises instead of matching no row."""
    monkeypatch.setenv("DATABASE_URL", URL)
    patch_connect(monkeypatch, PostgresLikeReadConn(TOP_ROWS))
    assert store.read_top("AAA", 5) != []
    assert store.read_top(ticker, 5) == []


@pytest.mark.parametrize("ticker", UNHOLDABLE_TICKERS, ids=UNHOLDABLE_IDS)
def test_read_top_unholdable_ticker_needs_database_url(monkeypatch, ticker):
    """Fails if an unholdable ticker answers before the missing DATABASE_URL is reported."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    patch_connect(monkeypatch, PostgresLikeReadConn(TOP_ROWS))
    with pytest.raises(DatabaseUnavailableError) as exc:
        store.read_top(ticker, 5)
    assert str(exc.value) == "DATABASE_URL is not set."


@pytest.mark.parametrize("ticker", UNHOLDABLE_TICKERS, ids=UNHOLDABLE_IDS)
def test_read_top_unholdable_ticker_connect_failure_is_unavailable(monkeypatch, ticker):
    """Fails if an unholdable ticker answers without connecting, hiding a connect failure."""
    monkeypatch.setenv("DATABASE_URL", URL)
    patch_connect(monkeypatch, error=psycopg.OperationalError("refused " + URL))
    with pytest.raises(DatabaseUnavailableError) as exc:
        store.read_top(ticker, 5)
    assert str(exc.value) == UNAVAILABLE


@pytest.mark.parametrize("ticker", UNHOLDABLE_TICKERS, ids=UNHOLDABLE_IDS)
def test_read_top_unholdable_ticker_cancelled_statement_is_timeout(monkeypatch, ticker):
    """Fails if an unholdable ticker returns early without querying, hiding a cancelled query."""
    monkeypatch.setenv("DATABASE_URL", URL)
    conn = PostgresLikeReadConn(TOP_ROWS, error=errors.QueryCanceled("canceled " + URL))
    patch_connect(monkeypatch, conn)
    with pytest.raises(QueryTimeoutError):
        store.read_top(ticker, 5)


@pytest.mark.parametrize("k", [2**63, 2**64, 10**30], ids=["2**63", "2**64", "10**30"])
def test_read_top_k_beyond_bigint_returns_all_rows(monkeypatch, k):
    """Fails if a k above the bigint limit is sent as is or raises a query error."""
    monkeypatch.setenv("DATABASE_URL", URL)
    patch_connect(monkeypatch, PostgresLikeReadConn(TOP_ROWS))
    assert store.read_top(None, BIGINT_MAX) == TOP_ROWS
    assert store.read_top(None, k) == TOP_ROWS
