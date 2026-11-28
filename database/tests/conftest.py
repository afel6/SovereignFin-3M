"""Fixtures shared by the PostgreSQL integration tests: one database rebuild per session."""

import csv
import os

import pytest
from psycopg.conninfo import make_conninfo

from data_pipeline.synth.generator import generate
from data_pipeline.synth.output import write_outputs
from database import rebuild
from database.tests.dash_seed import build_facts

TEST_DATABASE = "sovereignfin_test"
CONNECT_TIMEOUT_SECONDS = 10


def _read_csv(path):
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


@pytest.fixture(scope="session")
def env():
    missing = [n for n in rebuild.REQUIRED_ENV if not os.environ.get(n)]
    assert not missing, f"Set {', '.join(missing)} to run the PostgreSQL integration tests."
    return {name: os.environ[name] for name in rebuild.REQUIRED_ENV}


@pytest.fixture(scope="session")
def built(env, tmp_path_factory):
    data_dir = tmp_path_factory.mktemp("synth")
    write_outputs(generate(), data_dir)
    assert rebuild.main(["--database", TEST_DATABASE, "--data-dir", str(data_dir)]) == 0
    admin = env["DATABASE_URL_ADMIN"]
    base = {"dbname": TEST_DATABASE, "connect_timeout": CONNECT_TIMEOUT_SECONDS}
    return {
        "reader": make_conninfo(
            admin, user="sf_reader", password=env["SF_READER_PASSWORD"], **base
        ),
        "owner": make_conninfo(admin, user="sf_owner", password=env["SF_OWNER_PASSWORD"], **base),
        "csv": {t: _read_csv(data_dir / f"{t}.csv") for t in rebuild.CSV_TABLES},
    }


@pytest.fixture(scope="session")
def facts(built):
    return build_facts(built["csv"])


@pytest.fixture
def reader_url(built, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", built["reader"])
