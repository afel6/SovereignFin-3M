"""Scores one benchmark run row against its question."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from evaluation.core import metrics
from evaluation.core import questions as qmod

ID_SEPARATOR = ";"
LATE_PREFIX = "late_payments:"
LIST_SKIP_SUFFIXES = (":header", ":empty")
LIST_SHOWING_RE = re.compile(r"\bshowing (\d[\d,]*) of (\d[\d,]*) rows?\b", re.IGNORECASE)
LIST_ROWS_RE = re.compile(r"\b(\d[\d,]*) rows?\b", re.IGNORECASE)
TEN_K_KINDS = ("tenk", "two_source")
BAD_NUMBER = "A number in runs.csv cannot be read: check the file."


@dataclass(frozen=True)
class Scored:
    """One latest run row with its scores."""

    id: str
    kind: str
    arm: str
    question: str
    gold_answer: str
    gold_number: float | None
    outcome: str
    error: str
    answer: str
    cited_ids: tuple[str, ...]
    latency_ms: int
    latency_excl_429_ms: int
    numeric_match: bool | None
    numeric_match_scale_blind: bool | None
    token_f1: float
    citation_present: bool
    citation_correct: bool
    answered_wrong: bool | None
    lenient_match: bool | None
    hedged: bool | None
    cited_gold: int
    cited_n: int
    part_b_match: bool | None
    part_b_cited: bool | None
    overall: bool | None
    list_precision: float | None
    list_recall: float | None
    total_correct: bool | None
    route: tuple[str, ...]
    warnings: tuple[str, ...]


def read_int(row: Mapping[str, str], key: str) -> int:
    try:
        return int(float(row.get(key, "") or 0))
    except (ValueError, OverflowError) as error:
        raise ValueError(BAD_NUMBER) from error


def _split(text: str) -> tuple[str, ...]:
    return tuple(c for c in text.split(ID_SEPARATOR) if c)


def _is_list_row(question: qmod.Question) -> bool:
    return (
        question.kind in qmod.SQL_KINDS
        and bool(question.gold_ids)
        and all(i.startswith(LATE_PREFIX) for i in question.gold_ids)
    )


def _stated_totals(answer: str) -> list[int]:
    showing = [int(m.group(2).replace(",", "")) for m in LIST_SHOWING_RE.finditer(answer)]
    rest = LIST_SHOWING_RE.sub(" ", answer)
    return showing + [int(m.group(1).replace(",", "")) for m in LIST_ROWS_RE.finditer(rest)]


def _list_scores(
    question: qmod.Question, answered: bool, answer: str, cited: tuple[str, ...]
) -> tuple[float | None, float | None, bool | None]:
    if not _is_list_row(question):
        return None, None, None
    gold = set(question.gold_ids)
    listed = {c for c in cited if c.startswith(LATE_PREFIX) and not c.endswith(LIST_SKIP_SUFFIXES)}
    hits = len(listed & gold)
    stated = _stated_totals(answer)
    total_ok = answered and bool(stated) and all(t == len(gold) for t in stated)
    return (hits / len(listed) if listed else None), hits / len(gold), total_ok


def _gold_split(question: qmod.Question) -> tuple[float | None, tuple[float, ...]]:
    """Return the scored gold number and the golds of the question's other parts."""
    if question.kind not in TEN_K_KINDS:
        return question.gold_number, ()
    gold = qmod.gold_number(question.gold_answer)
    if question.kind == "two_source" and question.part_b_number is not None:
        return gold, (question.part_b_number,)
    return gold, ()


def _two_source(
    question: qmod.Question,
    answered: bool,
    answer: str,
    cited: tuple[str, ...],
    gold: float | None,
    a_match: bool | None,
) -> tuple[bool | None, bool | None, bool | None]:
    if question.kind != "two_source":
        return None, None, None
    part_b = question.part_b_number
    b_match = (
        part_b is not None
        and answered
        and metrics.quantity_match(answer, part_b)
        and not metrics.hedged(answer, part_b, () if gold is None else (gold,))
    )
    b_cited = bool(set(cited) & set(question.part_b_ids))
    a_cited = bool(set(cited) & set(question.gold_ids))
    return b_match, b_cited, bool(a_match) and a_cited and b_match and b_cited


def _number_scores(
    question: qmod.Question,
    answered: bool,
    answer: str,
    gold: float | None,
    others: tuple[float, ...],
) -> tuple[bool | None, bool | None, bool | None, bool | None]:
    """Return hedged, strict match, scale-blind match and lenient match of one answer."""
    is_hedged = None if gold is None else answered and metrics.hedged(answer, gold, others)
    matched = (
        None
        if gold is None
        else answered and metrics.quantity_match(answer, gold) and not is_hedged
    )
    blind_gold = (
        qmod.gold_number(question.gold_answer, scale=False)
        if question.kind in TEN_K_KINDS
        else gold
    )
    blind = (
        None
        if blind_gold is None
        else answered and metrics.numeric_match(answer, blind_gold, scale=False)
    )
    stored = question.gold_number
    lenient = None if stored is None else answered and metrics.numeric_match(answer, stored)
    return is_hedged, matched, blind, lenient


def score(question: qmod.Question, row: Mapping[str, str]) -> Scored:
    """Score one run row against its question."""
    answered = row["outcome"] == "answered"
    answer = row["answer"]
    cited = _split(row["cited_ids"])
    gold, others = _gold_split(question)
    is_hedged, matched, blind, lenient = _number_scores(question, answered, answer, gold, others)
    b_match, b_cited, overall = _two_source(question, answered, answer, cited, gold, matched)
    precision, recall, total_ok = _list_scores(question, answered, answer, cited)
    latency, backoff = read_int(row, "latency_ms"), read_int(row, "backoff_429_ms")
    return Scored(
        id=question.id,
        kind=question.kind,
        arm=row["arm"],
        question=question.question,
        gold_answer=question.gold_answer,
        gold_number=gold,
        outcome=row["outcome"],
        error=row["error"],
        answer=answer,
        cited_ids=cited,
        latency_ms=latency,
        latency_excl_429_ms=latency - backoff,
        numeric_match=matched,
        numeric_match_scale_blind=blind,
        token_f1=metrics.token_f1(answer if answered else "", question.gold_answer),
        citation_present=bool(cited),
        citation_correct=bool(set(cited) & set(question.gold_ids)),
        answered_wrong=None if matched is None else answered and not matched,
        lenient_match=lenient,
        hedged=is_hedged,
        cited_gold=len(set(cited) & set(question.gold_ids)),
        cited_n=len(set(cited)),
        part_b_match=b_match,
        part_b_cited=b_cited,
        overall=overall,
        list_precision=precision,
        list_recall=recall,
        total_correct=total_ok,
        route=_split(row.get("route", "")),
        warnings=_split(row.get("warnings", "")),
    )
