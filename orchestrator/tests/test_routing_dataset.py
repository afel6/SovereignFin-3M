"""Keyword routing and ticker linking over every question of the cleaned 10-K dataset."""

from pathlib import Path

import pandas as pd
import pytest

from orchestrator import entities, routing

pytestmark = pytest.mark.needs_data

PARQUET = Path(__file__).resolve().parents[2] / "data/processed/cleaned_10k_reports.parquet"
ROW_COUNT = 6987
MAX_FALSE_ROUTE_SHARE = 0.001


@pytest.fixture(scope="module")
def rows() -> pd.DataFrame:
    return pd.read_parquet(PARQUET, columns=["ticker", "question", "mentions_company"])


def test_dataset_has_all_rows(rows):
    """The cleaned dataset holds 6987 rows."""
    assert len(rows) == ROW_COUNT


def test_link_finds_the_ticker_of_every_company_mentioning_row(rows):
    """Where a row says it mentions its company, link() returns that row's ticker."""
    named = rows[rows["mentions_company"]]
    misses = [
        (row.ticker, row.question)
        for row in named.itertuples()
        if row.ticker not in entities.link(row.question).tickers
    ]
    assert misses == []


def test_sql_and_anomaly_rules_rarely_fire_on_filing_questions(rows):
    """The sql and anomaly keyword rules fire on at most 0.1% of the filing questions."""
    fired = [
        question
        for question in rows["question"]
        if routing.rule_routes(question) & {"sql", "anomaly"}
    ]
    assert len(fired) <= len(rows) * MAX_FALSE_ROUTE_SHARE, fired
