"""The three flows answered over the real Qdrant, PostgreSQL and models, with a scripted LLM."""

import csv
import time
from pathlib import Path

import pandas as pd
import pytest

from orchestrator import evidence, graph, messages
from orchestrator.api_contract import AskRequest
from orchestrator.tests.conftest import CANNED, draft_json, plan_json

pytestmark = pytest.mark.needs_data

ROOT = Path(__file__).resolve().parents[2]
DEADLINE_S = 120
RAG_DRAFT = draft_json("Apple reported its total net sales for the year [E1].")


def _csv_rows(name: str) -> list[dict[str, str]]:
    with (ROOT / "data" / name).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _ask(graphs, stub_llm, flow, replies):
    stub_llm(replies)
    request = AskRequest(question=flow.question)
    return graph.answer(graphs, request, time.monotonic() + DEADLINE_S)


def test_rag_cites_real_apple_passages(memory_graphs, stub_llm):
    """The rag answer cites context ids that exist in the cleaned dataset under AAPL."""
    flow = CANNED["rag"]
    response = _ask(memory_graphs, stub_llm, flow, [flow.replies[0], RAG_DRAFT])
    frame = pd.read_parquet(ROOT / "data/processed/cleaned_10k_reports.parquet")
    known = set(frame.loc[frame["ticker"] == "AAPL", "context_id"])
    assert response.outcome == "answered"
    assert response.citations
    assert {c.id for c in response.citations} <= known


def test_sql_cites_real_apple_vendors(memory_graphs, stub_llm):
    """The sql answer starts with the header citation and cites vendors present in vendors.csv."""
    flow = CANNED["sql"]
    response = _ask(memory_graphs, stub_llm, flow, list(flow.replies))
    ids = [c.id for c in response.citations]
    vendors = {row["vendor_id"] for row in _csv_rows("vendors.csv")}
    assert response.outcome == "answered"
    assert ids[:1] == ["late_payments:AAPL:header"]
    assert {i.rsplit(":", 1)[1] for i in ids[1:]} <= vendors


def test_anomaly_cites_real_tesla_transactions(memory_graphs, stub_llm):
    """The anomaly answer cites transaction ids that exist in transactions.csv for TSLA; a tie
    line, when the top score is shared, is the one other citation."""
    flow = CANNED["anomaly"]
    response = _ask(memory_graphs, stub_llm, flow, list(flow.replies))
    tesla = {r["company_id"] for r in _csv_rows("companies.csv") if r["ticker"] == "TSLA"}
    owner = {r["txn_id"]: r["company_id"] for r in _csv_rows("transactions.csv")}
    hits = [c.id for c in response.citations if not evidence.is_scope_item(c.id)]
    assert response.outcome == "answered"
    assert hits
    assert all(owner.get(i) in tesla for i in hits)
    assert {c.id for c in response.citations} - set(hits) <= {"anomaly:TSLA:header"}


def test_all_company_anomalies_of_a_year_cite_real_transactions_of_that_year(
    memory_graphs, stub_llm
):
    """Anomalies asked for 2023 cite transactions that transactions.csv invoices in 2023."""
    stub_llm([plan_json(routes=["anomaly"])])
    request = AskRequest(question="Which transactions looked suspicious in 2023?")
    response = graph.answer(memory_graphs, request, time.monotonic() + DEADLINE_S)
    invoiced = {r["txn_id"]: r["invoice_date"] for r in _csv_rows("transactions.csv")}
    hits = [c.id for c in response.citations if not evidence.is_scope_item(c.id)]
    assert response.outcome == "answered"
    assert hits
    assert all(invoiced.get(i, "").startswith("2023-") for i in hits)
    assert messages.W_ANOMALY_TRUNCATED not in response.warnings


def test_anomaly_summary_row_with_real_column_types_is_cited(memory_graphs, stub_llm):
    """The flagged-count row of anomaly_summary survives the output guard and is cited."""
    stub_llm([plan_json(routes=["sql"], companies=["Microsoft"], sql_query="anomaly_summary")])
    request = AskRequest(question="Any red flags in Microsoft invoices for 2022?")
    response = graph.answer(memory_graphs, request, time.monotonic() + DEADLINE_S)
    ids = [c.id for c in response.citations]
    rows = [
        i
        for i in ids
        if i.startswith("anomaly_summary:MSFT:") and not i.endswith((":header", ":empty"))
    ]
    assert response.outcome == "answered"
    assert messages.W_PRUNED not in response.warnings
    assert rows, ids
