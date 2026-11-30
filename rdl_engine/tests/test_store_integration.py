"""Integration tests of rdl_engine.store against PostgreSQL.

They need PostgreSQL 16 with DATABASE_URL_ADMIN, SF_OWNER_PASSWORD and SF_READER_PASSWORD set.
The database `sovereignfin_test` is rebuilt from the small hand-built data set.
"""

import csv
import os
from datetime import date

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from database import queries, rebuild
from rdl_engine import api, store
from rdl_engine.tests.fixture_data import write_fixture

pytestmark = pytest.mark.integration

TEST_DATABASE = "sovereignfin_test"
CONNECT_TIMEOUT_SECONDS = 10
MODEL_A, MODEL_B = "rdl-test-a", "rdl-test-b"
SNAP_OLD, SNAP_NEW = 100, 200
UNKNOWN_TXN = 10**9
REBUILD_MESSAGE = (
    "The database does not hold these transactions; rebuild it from the same data files."
)


def _read_csv(path):
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


@pytest.fixture(scope="module")
def env():
    missing = [n for n in rebuild.REQUIRED_ENV if not os.environ.get(n)]
    assert not missing, f"Set {', '.join(missing)} to run the PostgreSQL integration tests."
    return {name: os.environ[name] for name in rebuild.REQUIRED_ENV}


@pytest.fixture(scope="module")
def built(env, tmp_path_factory):
    fixture = write_fixture(tmp_path_factory.mktemp("rdl_store"))
    assert rebuild.main(["--database", TEST_DATABASE, "--data-dir", str(fixture.data_dir)]) == 0
    admin = env["DATABASE_URL_ADMIN"]
    base = {"dbname": TEST_DATABASE, "connect_timeout": CONNECT_TIMEOUT_SECONDS}
    return {
        "reader": make_conninfo(
            admin, user="sf_reader", password=env["SF_READER_PASSWORD"], **base
        ),
        "owner": make_conninfo(admin, user="sf_owner", password=env["SF_OWNER_PASSWORD"], **base),
        "csv": {t: _read_csv(fixture.data_dir / f"{t}.csv") for t in rebuild.CSV_TABLES},
        "ids": fixture.ids,
    }


@pytest.fixture
def reader_url(built, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", built["reader"])


def _delete_test_scores(owner_url):
    with psycopg.connect(owner_url, autocommit=True) as conn:
        conn.execute(
            "DELETE FROM anomaly_scores WHERE model_version = ANY(%(models)s)",
            {"models": [MODEL_A, MODEL_B]},
        )


@pytest.fixture(autouse=True)
def clean(built):
    """Remove the rows these tests wrote, before and after each test."""
    _delete_test_scores(built["owner"])
    yield
    _delete_test_scores(built["owner"])


def _expected(built, txn_id):
    txn = next(r for r in built["csv"]["transactions"] if int(r["txn_id"]) == txn_id)
    company = next(r for r in built["csv"]["companies"] if r["company_id"] == txn["company_id"])
    vendor = next(r for r in built["csv"]["vendors"] if r["vendor_id"] == txn["vendor_id"])
    return {
        "ticker": company["ticker"],
        "vendor_id": int(vendor["vendor_id"]),
        "vendor_name": vendor["vendor_name"],
        "amount": float(txn["amount"]),
        "invoice_date": date.fromisoformat(txn["invoice_date"]),
    }


def _write(built, ids, scores, model=MODEL_A, snapshot=SNAP_OLD):
    reasons = [[f"reason {i}"] for i in ids]
    return store.write_scores(built["owner"], ids, scores, reasons, model, snapshot)


def _trio(built):
    ids = built["ids"]
    return ids["spike/train"], ids["new_vendor/train"], ids["weekend/val"]


def test_top_anomalies_orders_by_score_with_joined_fields(built, reader_url):
    """Fails if the order is not by score descending, or a joined field is wrong or missing."""
    low, high, mid = _trio(built)
    assert _write(built, [low, high, mid], [0.25, 0.75, 0.5]) == 3
    hits = api.top_anomalies(None, 10)
    assert [h.transaction_id for h in hits] == [str(high), str(mid), str(low)]
    assert [h.score for h in hits] == pytest.approx([0.75, 0.5, 0.25])
    for hit, txn_id in zip(hits, (high, mid, low), strict=True):
        expected = _expected(built, txn_id)
        assert hit.ticker == expected["ticker"]
        assert hit.vendor_id == expected["vendor_id"]
        assert hit.vendor_name == expected["vendor_name"]
        assert hit.amount == pytest.approx(expected["amount"])
        assert hit.invoice_date == expected["invoice_date"]
        assert hit.reasons == [f"reason {txn_id}"]
        assert hit.model_version == MODEL_A


def test_hits_carry_the_payment_date_the_transactions_table_holds(built, reader_url):
    """Fails if a hit drops paid_on or takes it from another column or row."""
    ids = sorted(set(built["ids"].values()))
    assert _write(built, ids, [i / (len(ids) + 1) for i in range(1, len(ids) + 1)]) == len(ids)
    with psycopg.connect(built["owner"]) as conn:
        held = dict(
            conn.execute(
                "SELECT txn_id, paid_on FROM transactions WHERE txn_id = ANY(%(ids)s)",
                {"ids": ids},
            ).fetchall()
        )
    hits = api.top_anomalies(None, len(ids))
    assert {int(h.transaction_id) for h in hits} == set(ids)
    assert any(h.paid_on is not None for h in hits)
    for hit in hits:
        assert hit.paid_on == held[int(hit.transaction_id)]


def test_top_anomalies_filters_by_ticker(built, reader_url):
    """Fails if the ticker filter is ignored or matches another company."""
    low, high, mid = _trio(built)
    _write(built, [low, high, mid], [0.25, 0.75, 0.5])
    ticker = _expected(built, high)["ticker"]
    hits = api.top_anomalies(ticker, 10)
    assert {h.transaction_id for h in hits} == {
        str(t) for t in (low, high, mid) if _expected(built, t)["ticker"] == ticker
    }
    assert all(h.ticker == ticker for h in hits)
    assert api.top_anomalies("NOPE", 10) == []


def test_top_anomalies_limits_to_k(built, reader_url):
    """Fails if k is ignored, or k = 0 returns rows."""
    low, high, mid = _trio(built)
    _write(built, [low, high, mid], [0.25, 0.75, 0.5])
    assert [h.transaction_id for h in api.top_anomalies(None, 2)] == [str(high), str(mid)]
    assert api.top_anomalies(None, 0) == []


def test_older_snapshot_leaves_scores_and_newer_replaces(built, reader_url):
    """Fails if an older data_snapshot overwrites a newer one, or a newer one is refused."""
    low, high, _ = _trio(built)
    assert _write(built, [low, high], [0.25, 0.75], snapshot=SNAP_NEW) == 2
    assert _write(built, [low, high], [0.9, 0.1], snapshot=SNAP_OLD) == 0
    kept = api.top_anomalies(None, 10)
    assert [h.score for h in kept] == pytest.approx([0.75, 0.25])
    assert _write(built, [low, high], [0.3, 0.6], snapshot=SNAP_NEW + 1) == 2
    replaced = api.top_anomalies(None, 10)
    assert [h.transaction_id for h in replaced] == [str(high), str(low)]
    assert [h.score for h in replaced] == pytest.approx([0.6, 0.3])


def test_only_the_latest_scored_model_is_returned(built, reader_url):
    """Fails if rows of an older model show up, or a transaction appears twice."""
    low, high, mid = _trio(built)
    _write(built, [low, high], [0.95, 0.9], model=MODEL_A)
    _write(built, [high, mid], [0.2, 0.4], model=MODEL_B)
    hits = api.top_anomalies(None, 10)
    assert [h.transaction_id for h in hits] == [str(mid), str(high)]
    assert {h.model_version for h in hits} == {MODEL_B}


def test_unknown_transaction_asks_for_rebuild_and_writes_nothing(built, reader_url):
    """Fails if an id that is not in transactions is accepted or gives another message."""
    low, _, _ = _trio(built)
    with pytest.raises(queries.QueryError) as exc:
        _write(built, [low, UNKNOWN_TXN], [0.5, 0.5])
    assert str(exc.value) == REBUILD_MESSAGE
    assert api.top_anomalies(None, 10) == []


def test_ticker_postgresql_cannot_hold_is_unknown_and_empty(built, reader_url):
    """Fails if a NUL or lone-surrogate ticker raises, or is stripped to match a real one."""
    _write(built, list(_trio(built)), [0.25, 0.75, 0.5])
    ticker = _expected(built, _trio(built)[1])["ticker"]
    assert api.top_anomalies(ticker=ticker) != []
    assert api.top_anomalies(ticker=ticker[:1] + "\x00" + ticker[1:]) == []
    assert api.top_anomalies(ticker=ticker + "\ud800") == []


def test_k_beyond_bigint_returns_every_row_of_the_latest_model(built, reader_url):
    """Fails if a k above the bigint limit raises or returns fewer rows than k = 2**63 - 1."""
    ids = list(_trio(built))
    _write(built, ids, [0.25, 0.75, 0.5])
    everything = api.top_anomalies(k=2**63 - 1)
    assert len(everything) == len(ids)
    assert api.top_anomalies(k=2**63) == everything
