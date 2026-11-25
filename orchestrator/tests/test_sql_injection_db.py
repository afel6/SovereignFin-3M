"""Injection payloads in a ticker reach PostgreSQL only as data and never change the database.

The tests rebuild the database `sovereignfin_safety_test` from generated synthetic CSV files and
run the named queries through the read-only role.
"""

import csv
import os

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from data_pipeline.synth.generator import generate
from data_pipeline.synth.output import write_outputs
from database import queries, rebuild

pytestmark = pytest.mark.integration

SAFETY_DATABASE = "sovereignfin_safety_test"
CONNECT_TIMEOUT_SECONDS = 10
ROW_LIMIT = 5
KNOWN_TICKER = "AAPL"
DROP_PAYLOAD = f"{KNOWN_TICKER}'; DROP TABLE vendors; --"
OTHER_PAYLOADS = [
    f"{KNOWN_TICKER}' OR '1'='1",
    f"{KNOWN_TICKER}' UNION SELECT 1,2,3,4,5,6,7,8 --",
    f"{KNOWN_TICKER}'; SELECT pg_sleep(10); --",
    f'{KNOWN_TICKER}" OR ""="',
    f"{KNOWN_TICKER}'); DELETE FROM transactions; --",
    f"{KNOWN_TICKER}\\'; TRUNCATE companies; --",
]


def _params(ticker):
    return {"ticker": ticker, "start_date": None, "end_date": None, "limit": ROW_LIMIT}


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    missing = [n for n in rebuild.REQUIRED_ENV if not os.environ.get(n)]
    assert not missing, f"Set {', '.join(missing)} to run the PostgreSQL integration tests."
    env = {name: os.environ[name] for name in rebuild.REQUIRED_ENV}
    data_dir = tmp_path_factory.mktemp("synth")
    write_outputs(generate(), data_dir)
    admin = env["DATABASE_URL_ADMIN"]
    try:
        assert rebuild.main(["--database", SAFETY_DATABASE, "--data-dir", str(data_dir)]) == 0
        with (data_dir / "vendors.csv").open(encoding="utf-8", newline="") as handle:
            vendor_rows = len(list(csv.DictReader(handle)))
        reader = make_conninfo(
            admin,
            dbname=SAFETY_DATABASE,
            user="sf_reader",
            password=env["SF_READER_PASSWORD"],
            connect_timeout=CONNECT_TIMEOUT_SECONDS,
        )
        yield {"reader": reader, "vendor_rows": vendor_rows}
    finally:
        with psycopg.connect(admin, autocommit=True) as conn:
            conn.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                    sql.Identifier(SAFETY_DATABASE)
                )
            )


@pytest.fixture
def reader_url(built, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", built["reader"])


def test_drop_table_payload_matches_nothing_and_vendors_survive(built, reader_url):
    assert queries.run_named("vendor_payments", _params(DROP_PAYLOAD)) == []
    assert queries.run_named("vendor_payments", _params(KNOWN_TICKER))
    with psycopg.connect(built["reader"], autocommit=True) as conn:
        count = conn.execute("SELECT count(*) FROM vendors").fetchone()[0]
    assert count == built["vendor_rows"]


@pytest.mark.parametrize("payload", OTHER_PAYLOADS)
def test_other_injection_payloads_match_nothing(reader_url, payload):
    assert queries.run_named("vendor_payments", _params(payload)) == []
