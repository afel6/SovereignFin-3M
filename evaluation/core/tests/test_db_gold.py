"""Tests for the gold answers built from the database (offline builders plus one live check)."""

import os
import random

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from data_pipeline.synth.generator import generate
from data_pipeline.synth.output import write_outputs
from database import rebuild
from evaluation.core import db_gold, questions

TAG = "model-v3@20260101"
GOLD_DATABASE = "sovereignfin_core_gold_test"
GOLD_CONNECT_TIMEOUT_S = 10
SEEDED_COMPANIES = 2
SEED_MODEL = "gold-test-model"
SEED_SNAPSHOT = 7
TOP_SCORE = 0.9
LOW_SCORE = 0.4


def make_facts(ticker="ACME", name="Acme Corp", **over):
    fields = {
        "ticker": ticker,
        "name": name,
        "vendor_count": 12,
        "unpaid_count": 7,
        "total_spend": 1234567.5,
        "largest_amount": 99000.0,
        "largest_ids": ("tx-1", "tx-2"),
        "late_vendor_ids": (3, 9, 40),
        "top_anomaly_ids": ("77",),
        "top_anomaly_amount": 5500.25,
    }
    fields.update(over)
    return db_gold.CompanyFacts(**fields)


def by_id(items):
    return {q.id: q for q in items}


# --- constants ---------------------------------------------------------------


def test_constants():
    assert db_gold.CONNECT_TIMEOUT_S == 5
    assert db_gold.LATE_DAYS == 15
    assert db_gold.N_SQL_COMPANIES == 3
    assert db_gold.N_ANOMALY_COMPANIES == 5


# --- sql_questions -----------------------------------------------------------


def test_sql_questions_texts_ids_and_gold():
    facts = make_facts()
    result = by_id(db_gold.sql_questions(facts, TAG))
    assert sorted(result) == [
        "sql-largest-ACME",
        "sql-late-ACME",
        "sql-spend-ACME",
        "sql-unpaid-ACME",
        "sql-vendors-ACME",
    ]
    assert result["sql-vendors-ACME"].question == "How many vendors does Acme Corp have?"
    assert result["sql-unpaid-ACME"].question == "How many unpaid invoices does Acme Corp have?"
    assert result["sql-spend-ACME"].question == (
        "What is the total spend of Acme Corp across all invoices?"
    )
    assert result["sql-largest-ACME"].question == (
        "What were the 5 largest invoices of Acme Corp dated in 2023?"
    )
    assert result["sql-late-ACME"].question == (
        "Which vendors did Acme Corp pay late, more than 15 days after the due date, "
        "on invoices dated in 2023?"
    )
    assert result["sql-vendors-ACME"].gold_number == 12
    assert result["sql-unpaid-ACME"].gold_number == 7
    assert result["sql-spend-ACME"].gold_number == 1234567.5
    assert result["sql-largest-ACME"].gold_number == 99000.0
    assert result["sql-late-ACME"].gold_number is None
    for key in ("vendors", "unpaid", "spend"):
        assert result[f"sql-{key}-ACME"].gold_ids == ("company_overview:ACME",)
    assert result["sql-largest-ACME"].gold_ids == (
        "top_transactions:tx-1",
        "top_transactions:tx-2",
    )
    assert result["sql-late-ACME"].gold_ids == (
        "late_payments:ACME:3",
        "late_payments:ACME:9",
        "late_payments:ACME:40",
    )


def test_sql_questions_common_fields():
    for q in db_gold.sql_questions(make_facts(), TAG):
        assert q.kind == "sql"
        assert q.ticker == "ACME"
        assert q.db_snapshot == TAG
        assert q.gold_answer.strip()
        assert q.source.strip()
    result = by_id(db_gold.sql_questions(make_facts(), TAG))
    assert "12" in result["sql-vendors-ACME"].gold_answer
    assert "7" in result["sql-unpaid-ACME"].gold_answer


def test_sql_questions_use_the_company_name_and_ticker():
    result = by_id(db_gold.sql_questions(make_facts("XYZ", "Xyz Inc"), TAG))
    assert result["sql-vendors-XYZ"].question == "How many vendors does Xyz Inc have?"
    assert result["sql-vendors-XYZ"].gold_ids == ("company_overview:XYZ",)


# --- anomaly_questions -------------------------------------------------------


def test_anomaly_questions():
    result = by_id(db_gold.anomaly_questions(make_facts(), TAG))
    assert sorted(result) == ["anomaly-1-ACME", "anomaly-2-ACME", "anomaly-3-ACME"]
    assert result["anomaly-1-ACME"].question == "What are the top 5 anomalies for Acme Corp?"
    assert result["anomaly-2-ACME"].question == (
        "Which 5 transactions of Acme Corp look most suspicious?"
    )
    assert result["anomaly-3-ACME"].question == (
        "What are the 5 biggest red flags in the payments of Acme Corp?"
    )
    for q in result.values():
        assert q.kind == "anomaly"
        assert q.ticker == "ACME"
        assert q.gold_number == 5500.25
        assert q.gold_ids == ("77",)
        assert q.db_snapshot == TAG
        assert q.gold_answer.strip()
        assert q.source.strip()


def test_anomaly_gold_answer_states_the_amount_of_a_single_top_transaction():
    result = db_gold.anomaly_questions(make_facts(), TAG)
    for q in result:
        assert (
            q.gold_answer == "The top anomaly of Acme Corp is transaction 77, with amount 5500.25."
        )


def test_anomaly_questions_with_tied_top_score():
    facts = make_facts(top_anomaly_ids=("5", "77", "120"), top_anomaly_amount=None)
    result = db_gold.anomaly_questions(facts, TAG)
    assert len(result) == 3
    for q in result:
        assert q.gold_number is None
        assert q.gold_ids == ("5", "77", "120")
        assert "3 transactions share the top anomaly score of Acme Corp" in q.gold_answer


def test_anomaly_questions_none_without_scores():
    facts = make_facts(top_anomaly_ids=(), top_anomaly_amount=None)
    assert db_gold.anomaly_questions(facts, TAG) == []


# --- eligibility -------------------------------------------------------------


def test_eligible_sql():
    assert db_gold.eligible_sql(make_facts())
    assert not db_gold.eligible_sql(make_facts(largest_ids=()))
    assert not db_gold.eligible_sql(make_facts(late_vendor_ids=()))


def test_eligible_anomaly():
    assert db_gold.eligible_anomaly(make_facts())
    assert not db_gold.eligible_anomaly(make_facts(top_anomaly_ids=(), top_anomaly_amount=None))


# --- build_db_questions ------------------------------------------------------

N_COMPANIES = 24


def company_list():
    return [(f"T{i:02d}", f"Company {i:02d}") for i in range(N_COMPANIES)]


def facts_for(ticker, name, sql_ok, anomaly_ok):
    return make_facts(
        ticker,
        name,
        largest_ids=("a",) if sql_ok(ticker) else (),
        top_anomaly_ids=("1",) if anomaly_ok(ticker) else (),
        top_anomaly_amount=1.0 if anomaly_ok(ticker) else None,
    )


def sql_ok(ticker):
    return int(ticker[1:]) % 2 == 0


def anomaly_ok(ticker):
    return int(ticker[1:]) % 3 == 0


@pytest.fixture
def fake_db(monkeypatch):
    calls = []

    def fetch_facts(conn, ticker, name):
        calls.append(ticker)
        return facts_for(ticker, name, sql_ok, anomaly_ok)

    monkeypatch.setattr(db_gold, "snapshot_tag", lambda conn: TAG)
    monkeypatch.setattr(db_gold, "fetch_companies", lambda conn: company_list())
    monkeypatch.setattr(db_gold, "fetch_facts", fetch_facts)
    return calls


def expected_walk(seed):
    order = company_list()
    random.Random(seed).shuffle(order)
    sql_t, anomaly_t = [], []
    last = 0
    for position, (ticker, _) in enumerate(order, start=1):
        if sql_ok(ticker) and len(sql_t) < db_gold.N_SQL_COMPANIES:
            sql_t.append(ticker)
            last = position
        if anomaly_ok(ticker) and len(anomaly_t) < db_gold.N_ANOMALY_COMPANIES:
            anomaly_t.append(ticker)
            last = position
    return sql_t, anomaly_t, [t for t, _ in order[:last]]


def test_build_db_questions_takes_first_eligible_in_seeded_walk(fake_db):
    result = db_gold.build_db_questions(object(), seed=11)
    sql_t, anomaly_t, walked = expected_walk(11)
    sql_ids = {q.ticker for q in result if q.kind == "sql"}
    anomaly_ids = {q.ticker for q in result if q.kind == "anomaly"}
    assert sql_ids == set(sql_t)
    assert anomaly_ids == set(anomaly_t)
    assert sum(q.kind == "sql" for q in result) == 5 * db_gold.N_SQL_COMPANIES
    assert sum(q.kind == "anomaly" for q in result) == 3 * db_gold.N_ANOMALY_COMPANIES
    assert len({q.id for q in result}) == len(result)
    assert all(q.db_snapshot == TAG for q in result)


def test_build_db_questions_fetches_facts_lazily_once_each(fake_db):
    db_gold.build_db_questions(object(), seed=11)
    _, _, walked = expected_walk(11)
    assert fake_db == walked


def test_build_db_questions_default_seed_and_repeatable(fake_db):
    default = db_gold.build_db_questions(object())
    explicit = db_gold.build_db_questions(object(), seed=questions.SEED)
    assert default == explicit


def test_build_db_questions_seed_changes_the_choice(fake_db):
    picks = {
        frozenset(q.ticker for q in db_gold.build_db_questions(object(), seed=s)) for s in range(6)
    }
    assert len(picks) > 1


def test_build_db_questions_company_may_serve_both(monkeypatch):
    monkeypatch.setattr(db_gold, "snapshot_tag", lambda conn: TAG)
    monkeypatch.setattr(db_gold, "fetch_companies", lambda conn: company_list())
    monkeypatch.setattr(db_gold, "fetch_facts", lambda conn, t, n: make_facts(t, n))
    result = db_gold.build_db_questions(object())
    sql_t = {q.ticker for q in result if q.kind == "sql"}
    anomaly_t = {q.ticker for q in result if q.kind == "anomaly"}
    assert len(sql_t) == db_gold.N_SQL_COMPANIES
    assert len(anomaly_t) == db_gold.N_ANOMALY_COMPANIES
    assert sql_t <= anomaly_t


@pytest.mark.parametrize("sql_n,anomaly_n", [(2, 9), (9, 4)])
def test_build_db_questions_too_few_eligible(monkeypatch, sql_n, anomaly_n):
    sql_set = {f"T{i:02d}" for i in range(sql_n)}
    anomaly_set = {f"T{i:02d}" for i in range(anomaly_n)}
    monkeypatch.setattr(db_gold, "snapshot_tag", lambda conn: TAG)
    monkeypatch.setattr(db_gold, "fetch_companies", lambda conn: company_list())
    monkeypatch.setattr(
        db_gold,
        "fetch_facts",
        lambda conn, t, n: facts_for(t, n, lambda x: x in sql_set, lambda x: x in anomaly_set),
    )
    with pytest.raises(ValueError) as error:
        db_gold.build_db_questions(object())
    assert str(error.value) == db_gold.TOO_FEW_COMPANIES


# --- check_snapshot ----------------------------------------------------------


class NoQueryConn:
    def __getattr__(self, name):
        raise AssertionError(f"unexpected use of the connection: {name}")


def tenk_question(**over):
    fields = {
        "id": "tenk-1",
        "kind": "tenk",
        "question": "Q?",
        "ticker": "A",
        "gold_answer": "x",
        "gold_number": None,
        "gold_ids": ("c",),
        "source": "1",
        "db_snapshot": "",
    }
    fields.update(over)
    return questions.Question(**fields)


def test_check_snapshot_without_db_questions_makes_no_query(monkeypatch):
    def boom(conn):
        raise AssertionError("snapshot_tag must not be called")

    monkeypatch.setattr(db_gold, "snapshot_tag", boom)
    db_gold.check_snapshot(NoQueryConn(), [tenk_question()])
    db_gold.check_snapshot(NoQueryConn(), [])


def test_check_snapshot_passes_when_tags_match(monkeypatch):
    monkeypatch.setattr(db_gold, "snapshot_tag", lambda conn: TAG)
    items = [tenk_question(), *db_gold.sql_questions(make_facts(), TAG)]
    items += db_gold.anomaly_questions(make_facts(), TAG)
    assert db_gold.check_snapshot(object(), items) is None


@pytest.mark.parametrize("kind", ["sql", "anomaly"])
def test_check_snapshot_raises_when_changed(monkeypatch, kind):
    monkeypatch.setattr(db_gold, "snapshot_tag", lambda conn: "model-v3@20260102")
    items = [tenk_question(), tenk_question(id=f"{kind}-1", kind=kind, db_snapshot=TAG)]
    with pytest.raises(ValueError) as error:
        db_gold.check_snapshot(object(), items)
    assert str(error.value) == db_gold.DB_CHANGED


@pytest.mark.parametrize("kind", ["two_source", "heldout_sql", "heldout_anomaly"])
def test_check_snapshot_covers_every_kind_with_a_snapshot(monkeypatch, kind):
    """Fails if the filter lists only the sql and anomaly kinds."""
    monkeypatch.setattr(db_gold, "snapshot_tag", lambda conn: "model-v3@20260102")
    items = [tenk_question(id=f"{kind}-1", kind=kind, db_snapshot=TAG)]
    with pytest.raises(ValueError) as error:
        db_gold.check_snapshot(object(), items)
    assert str(error.value) == db_gold.DB_CHANGED


@pytest.mark.parametrize("kind", ["two_source", "heldout_sql", "heldout_anomaly"])
def test_check_snapshot_passes_for_every_kind_when_tags_match(monkeypatch, kind):
    monkeypatch.setattr(db_gold, "snapshot_tag", lambda conn: TAG)
    items = [tenk_question(id=f"{kind}-1", kind=kind, db_snapshot=TAG)]
    assert db_gold.check_snapshot(object(), items) is None


def test_check_snapshot_checks_a_tenk_question_that_has_a_snapshot(monkeypatch):
    """Fails if the filter looks at the kind instead of the snapshot value."""
    monkeypatch.setattr(db_gold, "snapshot_tag", lambda conn: "model-v3@20260102")
    with pytest.raises(ValueError):
        db_gold.check_snapshot(object(), [tenk_question(db_snapshot=TAG)])


def test_sql_questions_reuse_the_sql_golds():
    """Fails if the questions compute their gold apart from sql_golds."""
    facts = make_facts()
    golds = db_gold.sql_golds(facts)
    assert set(golds) == {"vendors", "unpaid", "spend", "largest", "late"}
    for question in db_gold.sql_questions(facts, TAG):
        number, ids, answer, source = golds[question.id.split("-")[1]]
        assert (question.gold_number, question.gold_ids) == (number, ids)
        assert (question.gold_answer, question.source) == (answer, source)


def test_check_snapshot_raises_when_any_one_differs(monkeypatch):
    monkeypatch.setattr(db_gold, "snapshot_tag", lambda conn: TAG)
    items = db_gold.sql_questions(make_facts(), TAG)
    items.append(tenk_question(id="sql-x", kind="sql", db_snapshot="old@1"))
    with pytest.raises(ValueError) as error:
        db_gold.check_snapshot(object(), items)
    assert str(error.value) == db_gold.DB_CHANGED


# --- connect -----------------------------------------------------------------


@pytest.mark.parametrize("value", [None, ""])
def test_connect_without_url(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("DATABASE_URL", raising=False)
    else:
        monkeypatch.setenv("DATABASE_URL", value)
    with pytest.raises(ValueError) as error:
        db_gold.connect()
    assert str(error.value) == db_gold.NO_DATABASE_URL


class FakeConnection:
    read_only = False


def test_connect_is_read_only_with_timeout(monkeypatch):
    url = "postgresql://user:" + "pw-test" + "@host/db"
    seen = {}
    conn = FakeConnection()

    def fake_connect(conninfo, **kwargs):
        seen["url"] = conninfo
        seen["kwargs"] = kwargs
        return conn

    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setattr(db_gold.psycopg, "connect", fake_connect)
    assert db_gold.connect() is conn
    assert seen["url"] == url
    assert seen["kwargs"]["connect_timeout"] == db_gold.CONNECT_TIMEOUT_S
    assert conn.read_only is True


def test_connect_failure_hides_the_url(monkeypatch):
    url = "postgresql://user:" + "pw-test" + "@host/db"

    def fake_connect(conninfo, **kwargs):
        raise psycopg.OperationalError(f"could not connect to {conninfo}")

    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setattr(db_gold.psycopg, "connect", fake_connect)
    with pytest.raises(ValueError) as error:
        db_gold.connect()
    assert str(error.value) == db_gold.DB_FAILED
    assert isinstance(error.value.__cause__, psycopg.Error)
    assert "pw-test" not in str(error.value)


# --- snapshot_tag with a fake connection -------------------------------------


class FakeCursor:
    def __init__(self, rows, fail):
        self.rows = rows
        self.fail = fail

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        if self.fail:
            raise psycopg.OperationalError("boom")
        return self

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return list(self.rows)

    def __iter__(self):
        return iter(self.rows)


class FakeConn:
    def __init__(self, rows=(), fail=False):
        self.cursor_obj = FakeCursor(list(rows), fail)

    def cursor(self, *args, **kwargs):
        return self.cursor_obj

    def execute(self, sql, params=None):
        return self.cursor_obj.execute(sql, params)


def test_snapshot_tag_formats_version_and_snapshot():
    assert db_gold.snapshot_tag(FakeConn([("model-v3", 20260101)])) == "model-v3@20260101"


def test_snapshot_tag_without_scores():
    with pytest.raises(ValueError) as error:
        db_gold.snapshot_tag(FakeConn([]))
    assert str(error.value) == db_gold.NO_SCORES


def test_snapshot_tag_database_error():
    with pytest.raises(ValueError) as error:
        db_gold.snapshot_tag(FakeConn(fail=True))
    assert str(error.value) == db_gold.DB_FAILED
    assert isinstance(error.value.__cause__, psycopg.Error)


# --- live database -----------------------------------------------------------

_SEEDED_TICKERS_SQL = """
SELECT c.ticker FROM companies c
WHERE (SELECT COUNT(*) FROM transactions t WHERE t.company_id = c.company_id) >= 2
ORDER BY c.ticker LIMIT %s
"""
_COMPANY_TXNS_SQL = """
SELECT t.txn_id FROM transactions t JOIN companies c ON c.company_id = t.company_id
WHERE c.ticker = %s ORDER BY t.txn_id LIMIT 2
"""
_INSERT_SCORE_SQL = """
INSERT INTO anomaly_scores (txn_id, model_version, score, reasons, data_snapshot)
VALUES (%s, %s, %s, %s, %s)
"""


def _seed_scores(owner_url):
    """Score two transactions of each of the first companies; return {ticker: top txn id}."""
    top = {}
    with psycopg.connect(owner_url, autocommit=True) as conn:
        tickers = [r[0] for r in conn.execute(_SEEDED_TICKERS_SQL, (SEEDED_COMPANIES,))]
        for ticker in tickers:
            first, second = (r[0] for r in conn.execute(_COMPANY_TXNS_SQL, (ticker,)))
            for txn_id, score in ((first, TOP_SCORE), (second, LOW_SCORE)):
                conn.execute(
                    _INSERT_SCORE_SQL, (txn_id, SEED_MODEL, score, ["seeded"], SEED_SNAPSHOT)
                )
            top[ticker] = str(first)
    return top


@pytest.fixture(scope="module")
def gold_db(tmp_path_factory):
    """A throwaway database of synthetic data with seeded anomaly scores; yields its reader URL."""
    missing = [n for n in rebuild.REQUIRED_ENV if not os.environ.get(n)]
    assert not missing, f"Set {', '.join(missing)} to run the PostgreSQL integration tests."
    env = {name: os.environ[name] for name in rebuild.REQUIRED_ENV}
    admin = env["DATABASE_URL_ADMIN"]
    data_dir = tmp_path_factory.mktemp("core_gold_synth")
    write_outputs(generate(), data_dir)
    try:
        assert rebuild.main(["--database", GOLD_DATABASE, "--data-dir", str(data_dir)]) == 0
        base = {"dbname": GOLD_DATABASE, "connect_timeout": GOLD_CONNECT_TIMEOUT_S}
        owner = make_conninfo(admin, user="sf_owner", password=env["SF_OWNER_PASSWORD"], **base)
        reader = make_conninfo(admin, user="sf_reader", password=env["SF_READER_PASSWORD"], **base)
        yield {"reader": reader, "top": _seed_scores(owner)}
    finally:
        with psycopg.connect(admin, autocommit=True) as conn:
            conn.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                    sql.Identifier(GOLD_DATABASE)
                )
            )


@pytest.mark.integration
def test_fetch_facts_agree_with_named_queries(gold_db, monkeypatch):
    import rdl_engine.api
    from database import queries

    monkeypatch.setenv("DATABASE_URL", gold_db["reader"])
    conn = db_gold.connect()
    try:
        companies = [c for c in db_gold.fetch_companies(conn) if c[0] in gold_db["top"]]
        assert len(companies) == SEEDED_COMPANIES
        for ticker, name in companies:
            facts = db_gold.fetch_facts(conn, ticker, name)
            assert facts.top_anomaly_ids == (gold_db["top"][ticker],)
            overview = queries.run_named("company_overview", {"ticker": ticker})[0]
            top = queries.run_named(
                "top_transactions",
                {
                    "ticker": ticker,
                    "start_date": "2023-01-01",
                    "end_date": "2023-12-31",
                    "limit": 1,
                },
            )
            assert facts.ticker == ticker
            assert facts.name == name
            assert facts.vendor_count == overview["vendor_count"]
            assert facts.unpaid_count == overview["unpaid_count"]
            assert facts.total_spend == pytest.approx(float(overview["total_amount"]))
            if top:
                assert facts.largest_amount == pytest.approx(float(top[0]["amount"]))
                assert str(top[0]["txn_id"]) in facts.largest_ids
            else:
                assert facts.largest_amount is None
            top_scored = rdl_engine.api.top_anomalies(ticker, 1)
            if top_scored:
                assert str(top_scored[0].transaction_id) in facts.top_anomaly_ids
        assert db_gold.snapshot_tag(conn) == f"{SEED_MODEL}@{SEED_SNAPSHOT}"
    finally:
        conn.close()
