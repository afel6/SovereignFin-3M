"""Static checks of the SQL files: placeholders, schema contract, grants and CSV columns."""

import re

import pytest

from data_pipeline.synth import constants
from database import queries, rebuild
from rdl_engine import store

PLACEHOLDER = re.compile(r"%\((\w+)\)s")
COMMENT = re.compile(r"--[^\n]*")
EXPECTED_NAMES = {
    "company_overview",
    "vendor_payments",
    "late_payments",
    "top_transactions",
    "anomaly_summary",
    "dash_summary",
    "dash_flag_heatmap",
    "dash_top_flags",
    "dash_flag_reasons",
    "dash_company",
    "dash_spend_sector_month",
    "dash_top_vendors",
    "dash_late_rate",
    "dash_days_to_pay",
    "dash_flag_windows",
    "dash_exhibit",
}


def _query_text(name: str) -> str:
    return (queries.QUERIES_DIR / f"{name}.sql").read_text(encoding="utf-8")


def _init_text() -> str:
    return rebuild.INIT_SQL.read_text(encoding="utf-8")


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def test_query_names_are_exactly_the_named_queries():
    assert set(queries.QUERY_PARAMS) == EXPECTED_NAMES
    files = {p.stem for p in queries.QUERIES_DIR.glob("*.sql")}
    assert files == EXPECTED_NAMES


@pytest.mark.parametrize("name", sorted(EXPECTED_NAMES))
def test_placeholders_match_declared_params(name):
    fixed = set(queries.FIXED_PARAMS.get(name, {}))
    expected = set(queries.QUERY_PARAMS[name]) | fixed
    assert set(PLACEHOLDER.findall(_query_text(name))) == expected


def test_fixed_params_are_query_names_and_disjoint_from_declared():
    assert set(queries.FIXED_PARAMS) <= EXPECTED_NAMES
    for name, fixed in queries.FIXED_PARAMS.items():
        assert not set(fixed) & set(queries.QUERY_PARAMS[name])


@pytest.mark.parametrize("name", sorted(EXPECTED_NAMES))
def test_no_other_format_markers(name):
    leftover = PLACEHOLDER.sub("", _query_text(name))
    assert "%" not in leftover
    assert "{" not in leftover
    assert "?" not in leftover
    assert "$1" not in leftover


@pytest.mark.parametrize(
    "fragment",
    [
        "score real NOT NULL CHECK (score BETWEEN 0 AND 1)",
        "reasons text[] NOT NULL",
        "data_snapshot bigint NOT NULL",
        "scored_at timestamptz NOT NULL DEFAULT now()",
        "PRIMARY KEY (txn_id, model_version)",
        "txn_id bigint REFERENCES transactions",
        "UNIQUE (vendor_id, invoice_number)",
        "CHECK (due_date >= invoice_date)",
        "CHECK (amount > 0)",
        "payment_terms_days IN (30, 45, 60, 90)",
        "GRANT SELECT ON ALL TABLES IN SCHEMA public TO sf_reader",
        "ALTER DEFAULT PRIVILEGES FOR ROLE sf_owner IN SCHEMA public"
        " GRANT SELECT ON TABLES TO sf_reader",
        "default_transaction_read_only = on",
        "statement_timeout = '5s'",
    ],
)
def test_init_sql_contains_contract_fragment(fragment):
    assert fragment in _squash(_init_text())


def test_init_sql_has_no_password_and_no_write_grant_to_reader():
    text = COMMENT.sub("", _init_text())
    assert not re.search(r"\bPASSWORD\b", text, re.IGNORECASE)
    for line in text.upper().splitlines():
        if "GRANT" in line and "SF_READER" in line:
            assert not re.search(r"\b(INSERT|UPDATE|DELETE|ALL PRIVILEGES)\b", line)


@pytest.mark.parametrize(
    ("table", "columns"),
    [
        ("companies", constants.COMPANY_COLUMNS),
        ("vendors", constants.VENDOR_COLUMNS),
        ("transactions", constants.TRANSACTION_COLUMNS),
    ],
)
def test_generator_columns_equal_copy_columns(table, columns):
    assert list(rebuild.CSV_TABLES[table]) == columns


LIMITED = {
    "vendor_payments",
    "late_payments",
    "top_transactions",
    "dash_top_flags",
    "dash_top_vendors",
}
TOTAL_ROWS_WINDOW = "COUNT(*) OVER () AS total_rows"
LIMIT_TAIL = "LIMIT %(limit)s::int"
LIMIT_PLACEHOLDER = "LIMIT %(limit)s"
FLAG_QUERIES = {
    "dash_summary",
    "dash_flag_heatmap",
    "dash_top_flags",
    "dash_flag_reasons",
    "dash_company",
    "dash_flag_windows",
    "dash_exhibit",
}
FLAG_RULE = "a.score >= %(min_score)s::real"
LATE_RULE = "t.paid_on - t.due_date > %(min_days_late)s"
MONTH_COLUMN = "date_trunc('month', t.invoice_date)::date AS month"
EVENT_DATE = "COALESCE(t.paid_on, t.invoice_date)"
EVENT_MONTH_COLUMN = f"date_trunc('month', {EVENT_DATE})::date AS month"
DATE_LITERAL = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
REASON_CASE_QUERIES = {"dash_top_flags", "dash_flag_reasons", "dash_exhibit"}
REASON_KINDS = (
    "'amount_spike'",
    "'duplicate_invoice'",
    "'weekend_payment'",
    "'new_vendor_large'",
    "'split_payment'",
)
CASE_BLOCK = re.compile(r"\bCASE\b.*?\bEND\b", re.DOTALL)


def _code(name: str) -> str:
    return _squash(COMMENT.sub("", _query_text(name))).strip()


def _nospace(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _latest_cte() -> str:
    start = store.TOP_SQL.index("WITH latest AS (")
    limit = store.TOP_SQL.index("LIMIT 1", start)
    end = store.TOP_SQL.index(")", limit) + 1
    return _nospace(store.TOP_SQL[start:end])


def test_exactly_the_limited_queries_take_a_limit_parameter():
    found = {n for n in EXPECTED_NAMES if LIMIT_PLACEHOLDER in _code(n)}
    assert found == LIMITED


@pytest.mark.parametrize("name", sorted(EXPECTED_NAMES))
def test_total_rows_window_count_only_on_limited_queries(name):
    assert (TOTAL_ROWS_WINDOW in _code(name)) == (name in LIMITED)


@pytest.mark.parametrize("name", sorted(LIMITED))
def test_total_rows_is_last_select_column_and_limit_ends_the_query(name):
    code = _code(name)
    assert code.endswith(LIMIT_TAIL)
    assert f"{TOTAL_ROWS_WINDOW} FROM " in code


@pytest.mark.parametrize("name", sorted(FLAG_QUERIES))
def test_flag_queries_use_the_flag_rule_and_the_latest_version(name):
    code = _code(name)
    assert FLAG_RULE in code
    assert _latest_cte() in _nospace(code)


def test_anomaly_summary_uses_the_same_flag_rule():
    assert FLAG_RULE in _code("anomaly_summary")


@pytest.mark.parametrize(
    "name", sorted(n for n in EXPECTED_NAMES if n.startswith("dash_") and n not in FLAG_QUERIES)
)
def test_non_flag_dash_queries_do_not_read_scores(name):
    assert "anomaly_scores" not in _code(name)


@pytest.mark.parametrize("name", ["dash_company", "dash_late_rate", "late_payments"])
def test_late_rule_is_shared(name):
    assert LATE_RULE in _code(name)


def _case_blocks(name: str) -> list[str]:
    return CASE_BLOCK.findall(_code(name))


def test_reason_case_blocks_are_identical_and_name_every_kind():
    block = _case_blocks("dash_top_flags")[0]
    for kind in REASON_KINDS:
        assert kind in block
    holders = {n for n in EXPECTED_NAMES if _case_blocks(n)}
    assert holders == REASON_CASE_QUERIES
    for name in sorted(holders):
        assert _case_blocks(name) == [block], name


@pytest.mark.parametrize("name", ["dash_spend_sector_month", "dash_late_rate"])
def test_month_column_is_the_invoice_month(name):
    assert MONTH_COLUMN in _code(name)


def test_heatmap_month_is_the_event_month():
    code = _code("dash_flag_heatmap")
    assert EVENT_MONTH_COLUMN in code
    assert MONTH_COLUMN not in code


@pytest.mark.parametrize("name", ["dash_flag_windows", "dash_exhibit"])
def test_window_queries_use_the_event_date(name):
    assert EVENT_DATE in _code(name)


@pytest.mark.parametrize("name", sorted(n for n in EXPECTED_NAMES if n.startswith("dash_")))
def test_dash_queries_hold_no_date_literal(name):
    assert not DATE_LITERAL.search(_code(name))
