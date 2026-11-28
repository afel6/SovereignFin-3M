"""When a knowledge-graph ask counts as a hit: the gold value must come from a source that answers
the asked relation, not from any record that happens to hold a gold string."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from evaluation.kg.questions import gold_found

KG, SQL, RAG = "kg", "sql", "rag"
ANSWERED = "answered"
SECTOR = "operates_in_sector"
# Named queries whose rows answer the asked relation for the company in their ticker parameter.
SQL_ANSWERS: dict[str, tuple[str, ...]] = {
    "operates_in_sector": ("company_overview",),  # its rows carry the company's sector
    "supplied_by": ("vendor_payments", "top_transactions"),  # vendors the company pays
    "pays_late_to": ("late_payments",),
    "shares_vendor_with": (),
}
# A company's own 10-K text can state its line of business; it names no ERP vendor or pair.
PASSAGE_RELATIONS = (SECTOR,)
# Lenient sector match: industry words per GICS sector label, written after reading the answers.
SECTOR_WORDS: dict[str, tuple[str, ...]] = {
    "Communication Services": ("telecommunication", "media company", "entertainment"),
    "Consumer Discretionary": (
        "retail",
        "restaurant",
        "hotel",
        "hospitality",
        "leisure",
        "automotive",
        "apparel",
        "home improvement",
    ),
    "Consumer Staples": (
        "household products",
        "personal care",
        "consumer products",
        "beverage",
        "food",
        "tobacco",
    ),
    "Energy": ("oil and gas", "petroleum", "natural gas"),
    "Financials": ("financial services", "payments", "banking", "insurance", "asset management"),
    "Health Care": (
        "healthcare",
        "pharmaceutical",
        "biopharmaceutical",
        "biotechnology",
        "medical",
        "life sciences",
    ),
    "Industrials": ("aerospace", "defense", "machinery", "airline", "railroad", "logistics"),
    "Information Technology": ("software", "semiconductor", "technology hardware", "it services"),
    "Materials": ("chemicals", "metals", "mining", "packaging", "construction materials"),
    "Real Estate": ("reit", "real estate investment trust"),
    "Utilities": ("electric utility", "utilities", "water utility"),
}


@dataclass(frozen=True)
class Record:
    """One piece of evidence: a fact, a SQL row or a 10-K passage, returned or cited.

    `name` is the fact's relation (kg), the named query (sql) or the context id (rag);
    `ticker` is the company the record belongs to (None for facts, or a query of all companies).
    """

    source: str
    name: str
    ticker: str | None
    text: str


@dataclass(frozen=True)
class Asked:
    """What the question asks: the relation and the company, by name and ticker."""

    relation: str
    head: str
    ticker: str | None
    gold: tuple[str, ...]


def answering_text(asked: Asked, record: Record) -> str | None:
    """The part of the record that may hold the answer, or None when it does not answer."""
    if record.source == KG:
        prefix = f"{asked.head} {asked.relation} "
        return record.text[len(prefix) :] if record.text.startswith(prefix) else None
    same_company = asked.ticker is not None and record.ticker == asked.ticker
    if record.source == SQL and record.name in SQL_ANSWERS.get(asked.relation, ()):
        return record.text if same_company else None
    if record.source == RAG and asked.relation in PASSAGE_RELATIONS:
        return record.text if same_company else None
    return None


def _word_found(words: Iterable[str], text: str) -> bool:
    """True when any word occurs in `text` at the start of a word, ignoring case."""
    lowered = text.casefold()
    return any(re.search(r"(?<!\w)" + re.escape(w.casefold()), lowered) for w in words if w)


def _matches(asked: Asked, text: str, lenient: bool) -> bool:
    if gold_found(asked.gold, text):
        return True
    return lenient and asked.relation == SECTOR and _word_found(_sector_words(asked), text)


def _sector_words(asked: Asked) -> tuple[str, ...]:
    return tuple(w for label in asked.gold for w in SECTOR_WORDS.get(label, ()))


def evidence_hit(asked: Asked, records: Iterable[Record], lenient: bool = False) -> bool:
    """A gold value (or, lenient, a sector word) occurs in a record that answers the relation."""
    texts = (answering_text(asked, r) for r in records)
    return any(t is not None and _matches(asked, t, lenient) for t in texts)


def answer_hit(
    asked: Asked, outcome: str, answer: str, cited: Iterable[Record], lenient: bool = False
) -> bool:
    """The answer states a gold value (or, lenient, a sector word) that a cited answering
    record also holds; only an answered ask can hit."""
    if outcome != ANSWERED:
        return False
    values = [*asked.gold, *(_sector_words(asked) if lenient and asked.relation == SECTOR else ())]
    for record in cited:
        text = answering_text(asked, record)
        if text is None:
            continue
        for value in values:
            if _matches_value(value, answer, asked) and _matches_value(value, text, asked):
                return True
    return False


def _matches_value(value: str, text: str, asked: Asked) -> bool:
    if value in asked.gold:
        return gold_found((value,), text)
    return _word_found((value,), text)
