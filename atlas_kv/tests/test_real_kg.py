"""Knowledge graph built from the real synthetic database and the real embedding model."""

import csv
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import pytest

from atlas_kv import api, build, index
from evaluation.kg import questions

pytestmark = pytest.mark.needs_data

REPO = Path(__file__).resolve().parents[2]
EXPECTED_DIM = 384
RELATIONS = ("operates_in_sector", "supplied_by", "pays_late_to", "shares_vendor_with")


@pytest.fixture(scope="module")
def kg_dir(tmp_path_factory):
    out = tmp_path_factory.mktemp("real_kg")
    build.build(REPO / "data", out, build.REFERENCE_CSV, build.CLEANED)
    return out


@pytest.fixture
def served(kg_dir, monkeypatch):
    monkeypatch.setattr(index, "KG_DIR", kg_dir)
    index.clear_cache()
    yield
    index.clear_cache()


def test_every_core_relation_has_triples(kg_dir):
    """Fails if a core relation produced no triple on the real data."""
    relations = pq.read_table(kg_dir / index.TRIPLES_FILE, columns=["relation"]).column("relation")
    counts = {r: relations.to_pylist().count(r) for r in RELATIONS}
    assert all(n > 0 for n in counts.values()), counts


def test_supplied_by_matches_distinct_company_vendor_pairs(kg_dir):
    """Fails if a pair is missed or repeated for each invoice."""
    with (REPO / "data" / "transactions.csv").open(encoding="utf-8", newline="") as handle:
        pairs = {(r["company_id"], r["vendor_id"]) for r in csv.DictReader(handle)}
    table = pq.read_table(kg_dir / index.TRIPLES_FILE, columns=["relation"])
    assert table.column("relation").to_pylist().count("supplied_by") == len(pairs)


def test_vectors_are_float32_with_model_width(kg_dir):
    """Fails if the vectors are not float32 or not 384 columns wide."""
    vectors = np.load(kg_dir / index.VECTORS_FILE)
    rows = pq.read_table(kg_dir / index.TRIPLES_FILE).num_rows
    assert vectors.dtype == np.float32
    assert vectors.shape == (rows, EXPECTED_DIM)


def test_sector_question_finds_the_sector_first(served):
    """Fails if the sector fact of Apple is not the best match for a sector question."""
    facts = api.lookup("Which sector does Apple Inc. operate in?", ["AAPL"])
    assert facts[0].relation == "operates_in_sector"
    assert facts[0].tail == "Information Technology"


def test_supplier_question_returns_supplier_facts(served):
    """Fails if suppliers of Apple do not fill the top 5 for a supplier question."""
    facts = api.lookup("Who are the suppliers of Apple Inc.?", ["AAPL"], k=5)
    assert [f.relation for f in facts] == ["supplied_by"] * 5


def test_buys_from_question_returns_only_supplied_by_facts(served):
    """Fails if the vendor-share facts, nearer by vector, crowd out the supplier facts."""
    facts = api.lookup("Name a vendor that Intuit Inc. buys from", ["INTU"])
    assert facts
    assert {f.relation for f in facts} == {"supplied_by"}


def test_every_kg_evaluation_question_gets_facts_of_its_relation(served):
    """Fails if any evaluation question gets no fact or a fact of another relation."""
    triples = questions.load_triples(index.KG_DIR / index.TRIPLES_FILE)
    failures = []
    for q in questions.build_questions(triples):
        facts = api.lookup(q.question, [q.ticker] if q.ticker else None, 8)
        if not facts or any(f.relation != q.relation for f in facts):
            failures.append((q.id, sorted({f.relation for f in facts})))
    assert failures == []
