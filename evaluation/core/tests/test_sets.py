"""Tests for the pure helpers of the held-out and two-source question sets (no database)."""

import importlib.util
import random
from pathlib import Path

import pytest

from evaluation.core import paraphrases, questions, sets

_SPEC = importlib.util.spec_from_file_location(
    "db_gold_test_helpers", Path(__file__).with_name("test_db_gold.py")
)
db_gold_helpers = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(db_gold_helpers)
make_facts = db_gold_helpers.make_facts

TAG = "model-v3@20260101"
SPEC_EXCLUDED = (
    "AAPL ABBV ABNB AMD AMZN AVGO AZO BAC BRK-A CMCSA CMG CRM DAL EA EBAY EFX ETSY F GILD GIS GM "
    "GME GOOGL HAS HD HLT HPE HPQ IBM ICE INTU JNJ JPM KR LLY LVS META MSFT NFLX NKE NVDA PG T "
    "TSLA UNH V WMT"
).split()
HELDOUT_KINDS = {
    "vendors": "heldout_sql",
    "unpaid": "heldout_sql",
    "spend": "heldout_sql",
    "largest": "heldout_sql",
    "late": "heldout_sql",
    "anomalies": "heldout_anomaly",
}
UNUSABLE_TEXT = "Is it 12 or 7 or 1234567.5?"


def make_tenk(qid="tenk-1-ACME", ticker="ACME", **over):
    fields = {
        "id": qid,
        "kind": "tenk",
        "question": "What was revenue?",
        "ticker": ticker,
        "gold_answer": "Revenue was 999 dollars.",
        "gold_number": 999.0,
        "gold_ids": ("ctx-1",),
        "source": "1",
        "db_snapshot": "",
    }
    fields.update(over)
    return questions.Question(**fields)


def by_intent(items):
    return {q.id.split("-")[1]: q for q in items}


# --- constants and eligibility -----------------------------------------------


def test_excluded_tickers_are_the_47_of_the_spec():
    """Fails if a ticker is missing or added."""
    assert len(sets.HELDOUT_EXCLUDED) == 47
    assert set(sets.HELDOUT_EXCLUDED) == set(SPEC_EXCLUDED)
    assert sets.N_HELDOUT_COMPANIES == 15
    assert sets.N_TWO_SOURCE == 20
    assert sets.HELDOUT_INTENTS == ("vendors", "unpaid", "spend", "largest", "late", "anomalies")
    assert sets.TWO_SOURCE_INTENTS == ("vendors", "unpaid", "spend", "largest")


def test_eligible_heldout_needs_largest_late_and_anomaly_ids():
    """Fails if one of the three conditions is not checked."""
    assert sets.eligible_heldout(make_facts()) is True
    assert sets.eligible_heldout(make_facts(largest_ids=())) is False
    assert sets.eligible_heldout(make_facts(late_vendor_ids=())) is False
    assert sets.eligible_heldout(make_facts(top_anomaly_ids=())) is False


# --- held-out questions ------------------------------------------------------


def test_heldout_questions_six_intents_ids_kinds_and_snapshot():
    out = sets.heldout_questions(make_facts(), 0, TAG)
    assert [q.id for q in out] == [f"held-{i}-ACME" for i in sets.HELDOUT_INTENTS]
    assert [q.kind for q in out] == [HELDOUT_KINDS[i] for i in sets.HELDOUT_INTENTS]
    assert {q.ticker for q in out} == {"ACME"}
    assert {q.db_snapshot for q in out} == {TAG}


def test_heldout_questions_gold_of_each_intent():
    """Fails if a gold differs from the database gold of the intent."""
    got = by_intent(sets.heldout_questions(make_facts(), 0, TAG))
    overview = ("company_overview:ACME",)
    assert (got["vendors"].gold_number, got["vendors"].gold_ids) == (12.0, overview)
    assert (got["unpaid"].gold_number, got["unpaid"].gold_ids) == (7.0, overview)
    assert (got["spend"].gold_number, got["spend"].gold_ids) == (1234567.5, overview)
    assert got["largest"].gold_number == 99000.0
    assert got["largest"].gold_ids == ("top_transactions:tx-1", "top_transactions:tx-2")
    assert got["late"].gold_number is None
    assert got["late"].gold_ids == tuple(f"late_payments:ACME:{v}" for v in (3, 9, 40))
    assert (got["anomalies"].gold_number, got["anomalies"].gold_ids) == (5500.25, ("77",))


def test_heldout_questions_tied_anomaly_has_every_id_and_no_number():
    facts = make_facts(top_anomaly_ids=("77", "78"), top_anomaly_amount=None)
    anomaly = by_intent(sets.heldout_questions(facts, 0, TAG))["anomalies"]
    assert anomaly.gold_ids == ("77", "78")
    assert anomaly.gold_number is None


@pytest.mark.parametrize("index", [0, 1, 4, 7])
def test_heldout_wording_rotates_with_company_and_intent_index(index):
    """Fails if the rotation ignores the company index or the intent index."""
    got = sets.heldout_questions(make_facts(), index, TAG)
    for intent_index, (intent, item) in enumerate(zip(sets.HELDOUT_INTENTS, got, strict=True)):
        templates = paraphrases.HELDOUT_TEMPLATES[intent]
        expected = templates[(index + intent_index) % len(templates)].format(name="Acme Corp")
        assert item.question == expected


def test_heldout_drops_a_question_whose_text_states_its_gold():
    """Fails if a gold number written in the question text is kept."""
    # Index 1 gives the anomaly wording "List the 5 transactions ..."; index 0 gives "five".
    facts = make_facts(top_anomaly_amount=5.0)
    dropped = sets.heldout_questions(facts, 1, TAG)
    assert "held-anomalies-ACME" not in [q.id for q in dropped]
    assert len(dropped) == 5
    assert "held-anomalies-ACME" in [q.id for q in sets.heldout_questions(facts, 0, TAG)]


def test_heldout_drops_largest_when_amount_equals_a_year_in_its_text():
    out = sets.heldout_questions(make_facts(largest_amount=2023.0), 0, TAG)
    assert "held-largest-ACME" not in [q.id for q in out]
    assert len(out) == 5


# --- select_heldout ----------------------------------------------------------


def company_pool():
    tickers = [f"C{i:02d}" for i in range(30)]
    return [(t, f"Name {t}") for t in [*tickers, *SPEC_EXCLUDED]]


def always_eligible(ticker, name):
    return make_facts(ticker, name)


def test_select_heldout_takes_15_of_the_seeded_shuffle_without_excluded():
    """Fails if an excluded ticker is picked or the shuffle is not seeded."""
    chosen = sets.select_heldout(company_pool(), always_eligible, questions.SEED)
    pool = [t for t, _ in company_pool() if t not in SPEC_EXCLUDED]
    random.Random(questions.SEED).shuffle(pool)
    assert [f.ticker for f in chosen] == pool[:15]
    assert not {f.ticker for f in chosen} & set(SPEC_EXCLUDED)


def test_select_heldout_other_seed_other_companies():
    first = sets.select_heldout(company_pool(), always_eligible, 1)
    second = sets.select_heldout(company_pool(), always_eligible, 2)
    assert [f.ticker for f in first] != [f.ticker for f in second]


def test_select_heldout_skips_a_company_without_late_vendors():
    """Fails if an ineligible company is taken."""
    pool = [t for t, _ in company_pool() if t not in SPEC_EXCLUDED]
    random.Random(questions.SEED).shuffle(pool)
    bad = pool[0]

    def facts_for(ticker, name):
        return make_facts(ticker, name, late_vendor_ids=() if ticker == bad else (1,))

    chosen = sets.select_heldout(company_pool(), facts_for, questions.SEED)
    assert [f.ticker for f in chosen] == pool[1:16]


def test_select_heldout_too_few_eligible_raises():
    def facts_for(ticker, name):
        return make_facts(ticker, name, top_anomaly_ids=() if ticker > "C13" else ("1",))

    with pytest.raises(ValueError):
        sets.select_heldout(company_pool(), facts_for, questions.SEED)


def test_select_heldout_never_counts_excluded_toward_the_minimum():
    """Fails if excluded companies fill the quota."""
    companies = [(t, t) for t in [*SPEC_EXCLUDED, *(f"C{i}" for i in range(14))]]
    with pytest.raises(ValueError):
        sets.select_heldout(companies, always_eligible, questions.SEED)


# --- two_source_candidates ---------------------------------------------------


def test_two_source_candidates_lowest_id_per_ticker_in_ticker_order():
    core = [
        make_tenk("tenk-9", "BBB"),
        make_tenk("tenk-2", "BBB"),
        make_tenk("tenk-5", "AAA"),
        make_tenk("tenk-3", "AAA", gold_answer="No figure here.", gold_number=None),
        make_tenk("sql-1", "CCC", kind="sql"),
    ]
    assert [q.id for q in sets.two_source_candidates(core)] == ["tenk-5", "tenk-2"]


def test_two_source_candidates_use_the_strict_gold_of_the_answer():
    """Fails if the stored gold_number is used (an identifier answer counts as numeric)."""
    core = [
        make_tenk("tenk-1", "AAA", gold_answer="On page S-1", gold_number=1.0),
        make_tenk("tenk-2", "AAA", gold_answer="Revenue was 5 dollars.", gold_number=None),
    ]
    assert [q.id for q in sets.two_source_candidates(core)] == ["tenk-2"]


# --- two_source_question -----------------------------------------------------


def test_two_source_question_fields_for_the_first_intent():
    tenk = make_tenk()
    got = sets.two_source_question(tenk, make_facts(), 0, TAG)
    clause = paraphrases.ERP_CLAUSES["vendors"][0].format(name="Acme Corp")
    assert got.id == "two-vendors-ACME"
    assert got.kind == "two_source"
    assert got.question == f"{tenk.question} {clause}"
    assert got.source == tenk.id
    assert (got.ticker, got.db_snapshot) == ("ACME", TAG)
    assert (got.gold_answer, got.gold_number, got.gold_ids) == (
        tenk.gold_answer,
        999.0,
        ("ctx-1",),
    )
    assert got.part_b_answer == "Acme Corp has 12 vendors."
    assert got.part_b_number == 12.0
    assert got.part_b_ids == ("company_overview:ACME",)


@pytest.mark.parametrize(
    ("index", "intent", "number", "ids"),
    [
        (1, "unpaid", 7.0, ("company_overview:ACME",)),
        (2, "spend", 1234567.5, ("company_overview:ACME",)),
        (3, "largest", 99000.0, ("top_transactions:tx-1", "top_transactions:tx-2")),
        (4, "vendors", 12.0, ("company_overview:ACME",)),
    ],
)
def test_two_source_intent_and_clause_start_at_index_modulo(index, intent, number, ids):
    """Fails if the intent or the clause does not follow the index."""
    got = sets.two_source_question(make_tenk(), make_facts(), index, TAG)
    clauses = paraphrases.ERP_CLAUSES[intent]
    clause = clauses[index % len(clauses)].format(name="Acme Corp")
    assert got.id == f"two-{intent}-ACME"
    assert got.question == f"What was revenue? {clause}"
    assert (got.part_b_number, got.part_b_ids) == (number, ids)


def test_two_source_moves_on_when_the_erp_gold_is_none():
    """Fails if a missing largest amount is accepted."""
    facts = make_facts(largest_amount=None, largest_ids=())
    got = sets.two_source_question(make_tenk(), facts, 3, TAG)
    assert got.id == "two-vendors-ACME"
    assert got.part_b_number == 12.0


def test_two_source_moves_on_when_the_gold_appears_in_the_question_text():
    """Fails if the ERP gold stated in the 10-K question is accepted."""
    tenk = make_tenk(question="Did it have 12 segments?")
    got = sets.two_source_question(tenk, make_facts(), 0, TAG)
    assert got.id == "two-unpaid-ACME"


def test_two_source_moves_on_when_the_gold_appears_in_the_tenk_answer():
    """Fails if the 10-K gold answer is not compared with the ERP gold."""
    tenk = make_tenk(gold_answer="There were 12 segments.", gold_number=12.0)
    got = sets.two_source_question(tenk, make_facts(), 0, TAG)
    assert got.id == "two-unpaid-ACME"


def test_two_source_moves_on_when_the_tenk_gold_appears_in_the_erp_sentence():
    """Fails if the ERP sentence is not searched for the 10-K gold."""
    tenk = make_tenk(gold_answer="The count is one dozen.", gold_number=12.0)
    got = sets.two_source_question(tenk, make_facts(), 0, TAG)
    assert got.id == "two-unpaid-ACME"


def test_two_source_is_none_when_no_intent_is_usable():
    tenk = make_tenk(question=UNUSABLE_TEXT)
    facts = make_facts(largest_amount=None, largest_ids=())
    assert sets.two_source_question(tenk, facts, 0, TAG) is None


# --- select_two_source -------------------------------------------------------


def core_set(n):
    out = []
    for i in range(n):
        ticker = f"T{i:02d}"
        out.append(make_tenk(f"tenk-2-{ticker}", ticker))
        out.append(make_tenk(f"tenk-1-{ticker}", ticker))
    return out


def shuffled_tickers(n, seed=questions.SEED):
    tickers = [f"T{i:02d}" for i in range(n)]
    random.Random(seed).shuffle(tickers)
    return tickers


def lookup(ticker):
    return make_facts(ticker, f"Name {ticker}")


def test_select_two_source_takes_20_in_seeded_order_with_rotating_intents():
    """Fails if the order is not the seeded shuffle or the intent skips ahead."""
    got = sets.select_two_source(core_set(26), lookup, TAG, questions.SEED)
    order = shuffled_tickers(26)[:20]
    assert [q.ticker for q in got] == order
    for k, item in enumerate(got):
        assert item.id == f"two-{sets.TWO_SOURCE_INTENTS[k % 4]}-{item.ticker}"
        assert item.source == f"tenk-1-{item.ticker}"
        assert item.kind == "two_source"
        assert item.db_snapshot == TAG


def test_select_two_source_skipped_tickers_do_not_advance_the_index():
    """Fails if a ticker with no facts or no usable intent counts toward i."""
    order = shuffled_tickers(26)
    no_facts, unusable = order[0], order[1]
    core = [q for q in core_set(26) if q.ticker != unusable]
    core += [make_tenk(f"tenk-{n}-{unusable}", unusable, question=UNUSABLE_TEXT) for n in (1, 2)]

    def facts_for(ticker):
        if ticker == no_facts:
            return None
        if ticker == unusable:
            return make_facts(ticker, ticker, largest_amount=None, largest_ids=())
        return lookup(ticker)

    got = sets.select_two_source(core, facts_for, TAG, questions.SEED)
    assert len(got) == 20
    assert not {no_facts, unusable} & {q.ticker for q in got}
    assert got[0].id == f"two-vendors-{order[2]}"
    assert got[1].id == f"two-unpaid-{order[3]}"


def test_select_two_source_too_few_questions_raises():
    with pytest.raises(ValueError):
        sets.select_two_source(core_set(19), lookup, TAG, questions.SEED)


def test_select_two_source_uses_one_question_per_ticker():
    got = sets.select_two_source(core_set(30), lookup, TAG, questions.SEED)
    assert len({q.ticker for q in got}) == len(got) == 20
