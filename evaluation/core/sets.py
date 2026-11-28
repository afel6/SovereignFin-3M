"""Held-out database questions and two-source questions, with gold computed from the database."""

from __future__ import annotations

import random
from collections.abc import Callable, Iterable, Sequence

import psycopg

from evaluation.core import db_gold, paraphrases
from evaluation.core.db_gold import CompanyFacts
from evaluation.core.metrics import numeric_match
from evaluation.core.questions import SEED, Question, gold_number

HELDOUT_EXCLUDED = tuple(
    (
        "AAPL ABBV ABNB AMD AMZN AVGO AZO BAC BRK-A CMCSA CMG CRM DAL EA EBAY EFX ETSY F GILD GIS "
        "GM GME GOOGL HAS HD HLT HPE HPQ IBM ICE INTU JNJ JPM KR LLY LVS META MSFT NFLX NKE NVDA "
        "PG T TSLA UNH V WMT"
    ).split()
)
N_HELDOUT_COMPANIES = 15
N_TWO_SOURCE = 20
HELDOUT_INTENTS = ("vendors", "unpaid", "spend", "largest", "late", "anomalies")
TWO_SOURCE_INTENTS = ("vendors", "unpaid", "spend", "largest")
ANOMALY_INTENT = "anomalies"

TOO_FEW_TWO_SOURCE = "Too few companies have the data needed for the two-source questions."

FactsLookup = Callable[[str], CompanyFacts | None]


def _gold(facts: CompanyFacts, intent: str) -> db_gold.GoldTuple:
    if intent == ANOMALY_INTENT:
        return db_gold.anomaly_gold(facts)
    return db_gold.sql_golds(facts)[intent]


def eligible_heldout(facts: CompanyFacts) -> bool:
    """True when the company has largest invoices, late vendors and an anomaly score."""
    return db_gold.eligible_sql(facts) and db_gold.eligible_anomaly(facts)


def heldout_questions(facts: CompanyFacts, index: int, tag: str) -> list[Question]:
    """Build the held-out questions of the index-th company.

    A gold number that the question text already states drops that question."""
    out: list[Question] = []
    for intent_index, intent in enumerate(HELDOUT_INTENTS):
        templates = paraphrases.HELDOUT_TEMPLATES[intent]
        text = templates[(index + intent_index) % len(templates)].format(name=facts.name)
        number, ids, answer, source = _gold(facts, intent)
        if number is not None and numeric_match(text, number):
            continue
        kind = "heldout_anomaly" if intent == ANOMALY_INTENT else "heldout_sql"
        out.append(
            Question(
                id=f"held-{intent}-{facts.ticker}",
                kind=kind,
                question=text,
                ticker=facts.ticker,
                gold_answer=answer,
                gold_number=number,
                gold_ids=ids,
                source=source,
                db_snapshot=tag,
            )
        )
    return out


def select_heldout(
    companies: Sequence[tuple[str, str]],
    facts_for: Callable[[str, str], CompanyFacts],
    seed: int,
) -> list[CompanyFacts]:
    """Shuffle the companies that are not excluded and keep the first eligible ones."""
    pool = [c for c in companies if c[0] not in HELDOUT_EXCLUDED]
    random.Random(seed).shuffle(pool)
    chosen: list[CompanyFacts] = []
    for ticker, name in pool:
        if len(chosen) == N_HELDOUT_COMPANIES:
            break
        facts = facts_for(ticker, name)
        if eligible_heldout(facts):
            chosen.append(facts)
    if len(chosen) < N_HELDOUT_COMPANIES:
        raise ValueError(db_gold.TOO_FEW_COMPANIES)
    return chosen


def build_heldout(conn: psycopg.Connection, seed: int = SEED) -> list[Question]:
    """Sample the held-out database questions from the database."""
    tag = db_gold.snapshot_tag(conn)
    chosen = select_heldout(
        db_gold.fetch_companies(conn), lambda t, n: db_gold.fetch_facts(conn, t, n), seed
    )
    return [q for i, f in enumerate(chosen) for q in heldout_questions(f, i, tag)]


def _usable(tenk: Question, text: str, intent: str, facts: CompanyFacts) -> bool:
    number, _ids, answer, _source = _gold(facts, intent)
    gold = tenk.gold_number
    if number is None or gold is None:
        return False
    return not (
        numeric_match(text, number)
        or numeric_match(tenk.gold_answer, number)
        or numeric_match(answer, gold)
    )


def two_source_question(
    tenk: Question, facts: CompanyFacts, index: int, tag: str
) -> Question | None:
    """Join a core 10-K question with an ERP clause of the first usable intent, or None."""
    for step in range(len(TWO_SOURCE_INTENTS)):
        intent = TWO_SOURCE_INTENTS[(index + step) % len(TWO_SOURCE_INTENTS)]
        clauses = paraphrases.ERP_CLAUSES[intent]
        text = f"{tenk.question} {clauses[index % len(clauses)].format(name=facts.name)}"
        if not _usable(tenk, text, intent, facts):
            continue
        number, ids, answer, _source = _gold(facts, intent)
        return Question(
            id=f"two-{intent}-{tenk.ticker}",
            kind="two_source",
            question=text,
            ticker=tenk.ticker,
            gold_answer=tenk.gold_answer,
            gold_number=tenk.gold_number,
            gold_ids=tenk.gold_ids,
            source=tenk.id,
            db_snapshot=tag,
            part_b_answer=answer,
            part_b_number=number,
            part_b_ids=ids,
        )
    return None


def two_source_candidates(core_questions: Iterable[Question]) -> list[Question]:
    """The lowest-id 10-K question with a numeric gold of each ticker, in ticker order."""
    best: dict[str, Question] = {}
    for q in sorted(core_questions, key=lambda q: q.id):
        if q.kind == "tenk" and gold_number(q.gold_answer) is not None:
            best.setdefault(q.ticker, q)
    return [best[t] for t in sorted(best)]


def select_two_source(
    core_questions: Iterable[Question], facts_for: FactsLookup, tag: str, seed: int
) -> list[Question]:
    """Walk the seeded shuffle of tickers until N_TWO_SOURCE questions are built."""
    candidates = two_source_candidates(core_questions)
    random.Random(seed).shuffle(candidates)
    out: list[Question] = []
    for tenk in candidates:
        if len(out) == N_TWO_SOURCE:
            break
        facts = facts_for(tenk.ticker)
        built = two_source_question(tenk, facts, len(out), tag) if facts else None
        if built is not None:
            out.append(built)
    if len(out) < N_TWO_SOURCE:
        raise ValueError(TOO_FEW_TWO_SOURCE)
    return out


def build_two_source(
    conn: psycopg.Connection, core_questions: Sequence[Question], seed: int = SEED
) -> list[Question]:
    """Sample the two-source questions from the core questions and the database."""
    tag = db_gold.snapshot_tag(conn)
    names = dict(db_gold.fetch_companies(conn))

    def facts_for(ticker: str) -> CompanyFacts | None:
        name = names.get(ticker)
        return None if name is None else db_gold.fetch_facts(conn, ticker, name)

    return select_two_source(core_questions, facts_for, tag, seed)
