"""The pending-claim rules behind verify.py.

verify.py loads this file by its path, on first use; this file takes its constants and readers
from verify.py. Standard library only.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

from verify import (
    ID_SEPARATOR,
    MARKER_RE,
    MISMATCHES,
    MISSING,
    NUMBER_RE,
    NUMERIC_TOLERANCE,
    OUTCOMES_NEXT,
    QUESTIONS,
    QUESTIONS_HELDOUT,
    QUESTIONS_TWO,
    READ_ERRORS,
    RUNS,
    SCALES,
    UNREADABLE,
    UNROUTED_RELATION,
    _csv_rows,
    _json_rows,
    _kg_count,
    _mean,
    pending_names,
)

IDENTIFIER_RE = re.compile(r"[A-Za-z]\d|[A-Za-z0-9]-\d")
ID_BEFORE_RE = re.compile(r"(?:[A-Za-z]|[A-Za-z0-9]-)$")
ID_AFTER_RE = re.compile(r"-[A-Za-z0-9]")
HEDGE_CUE_RE = re.compile(
    r"\b(?:one|another|other|a second|a different) "
    r"(?:source|passage|document|filing|report)s?\b"
    r"|\b(?:two|several|multiple) (?:different|conflicting|distinct) "
    r"(?:figures|values|amounts|numbers)\b"
    r"|\bconflicting\b"
    r"|\b(?:sources|figures|values|amounts|numbers) (?:differ|disagree|conflict)\b",
    re.IGNORECASE,
)
LIST_SHOWING_RE = re.compile(r"\bshowing (\d[\d,]*) of (\d[\d,]*) rows?\b", re.IGNORECASE)
LIST_ROWS_RE = re.compile(r"\b(\d[\d,]*) rows?\b", re.IGNORECASE)
LATE_PREFIX = "late_payments:"
LIST_SKIP_SUFFIXES = (":header", ":empty")
MAX_GOLD_WORDS = 20
YEAR_MIN, YEAR_MAX = 1900, 2099
UNIT_PERCENT, UNIT_MONEY, UNIT_PLAIN = "percent", "money", "plain"
SQL_KINDS = ("sql", "heldout_sql")
TEN_K_KINDS = ("tenk", "two_source")
ANSWERED = "answered"


# ---------------------------------------------------------------- knowledge graph, recomputed

# Copies of evaluation/kg/scoring.py (a test pins them equal).
SQL_ANSWERS: dict[str, tuple[str, ...]] = {
    "operates_in_sector": ("company_overview",),  # its rows carry the company's sector
    "supplied_by": ("vendor_payments", "top_transactions"),  # vendors the company pays
    "pays_late_to": ("late_payments",),
    "shares_vendor_with": (),
}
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
KG_FLAGS = ("evidence_hit", "answer_hit", "lenient_evidence_hit", "lenient_answer_hit")
SECTOR = "operates_in_sector"


class Rec(NamedTuple):
    source: str
    name: str
    ticker: str | None
    text: str


def answering(record: Rec, relation: str, head: str, ticker: str | None) -> str | None:
    """The part of the record that may hold the answer to the relation, or None."""
    if record.source == "kg":
        prefix = f"{head} {relation} "
        return record.text[len(prefix) :] if record.text.startswith(prefix) else None
    same = ticker is not None and record.ticker == ticker
    if record.source == "sql" and record.name in SQL_ANSWERS[relation]:
        return record.text if same else None
    if record.source == "rag" and relation == SECTOR and same:
        return record.text
    return None


def found(value: str, text: str) -> bool:
    return value != "" and value.casefold() in text.casefold()


def word(w: str, text: str) -> bool:
    return re.search(r"(?<!\w)" + re.escape(w.casefold()), text.casefold()) is not None


def _cited(row: dict) -> list[Rec]:
    parts = zip(
        row["citations"],
        row["citation_sources"],
        row["citation_tickers"],
        row["citation_texts"],
        strict=True,
    )
    return [Rec(s, i.split(":", 1)[0] if s == "sql" else i, t, x) for i, s, t, x in parts]


def recompute_flags(row: dict) -> dict[str, bool]:
    """The four hit flags of one outcome line, from its raw answer, evidence and citations."""
    if row["error"] is not None:
        return dict.fromkeys(KG_FLAGS, False)
    rel, head, ticker, gold = row["relation"], row["head"], row["ticker"], row["gold"]
    evidence = [Rec(e["source"], e["name"], e["ticker"], e["text"]) for e in row["evidence"]]
    ev = [a for r in evidence if (a := answering(r, rel, head, ticker)) is not None]
    ci = [a for r in _cited(row) if (a := answering(r, rel, head, ticker)) is not None]
    answered, answer = row["outcome"] == ANSWERED, row["answer"]
    words = [w for g in gold for w in SECTOR_WORDS.get(g, ())] if rel == SECTOR else []
    hit = any(found(g, a) for a in ev for g in gold)
    ans = answered and any(found(g, answer) and found(g, c) for c in ci for g in gold)
    return {
        "evidence_hit": hit,
        "answer_hit": ans,
        "lenient_evidence_hit": hit or any(word(w, a) for a in ev for w in words),
        "lenient_answer_hit": ans
        or (answered and any(word(w, answer) and word(w, c) for c in ci for w in words)),
    }


def _kg_recomputed(root: Path) -> tuple[list[dict], int]:
    """The outcome lines with recomputed flags, and how many lines had a stored flag differ."""
    rows, mismatches = [], 0
    for row in _json_rows(root / OUTCOMES_NEXT):
        if not all(isinstance(row, dict) and k in row for k in ("level", "arm", "relation")):
            raise ValueError("a line lacks level, arm or relation")
        try:
            flags = recompute_flags(row)
        except (TypeError, AttributeError) as exc:
            raise ValueError("a line does not match the layout") from exc
        mismatches += any(row.get(k) is not flags[k] for k in KG_FLAGS)
        rows.append({**row, **flags})
    return rows, mismatches


def _kg_recomputed_value(name: str, root: Path, cache: dict) -> str:
    if OUTCOMES_NEXT not in cache:
        cache[OUTCOMES_NEXT] = _kg_recomputed(root)
    rows, mismatches = cache[OUTCOMES_NEXT]
    if name == MISMATCHES:
        return str(mismatches)
    _, group, arm, key = name.split(".")
    skip = UNROUTED_RELATION if group.endswith(UNROUTED_RELATION) else None
    try:
        return _kg_count(rows, group.split("_")[0], arm, key, skip)
    except KeyError as exc:
        raise NoRows from exc


# ---------------------------------------------------------------- pending claims


class NoRows(Exception):
    """No row exists yet for the arm and kind a pending claim asks about."""


class Num(NamedTuple):
    value: float
    is_year: bool
    unit: str


def _num(m: re.Match[str], scale: bool) -> Num | None:
    raw = m.group("num").rstrip(",")
    try:
        value = float(raw.replace(",", ""))
    except ValueError:
        return None
    word = m.group("scale")
    if scale and word:
        value *= SCALES[word.lower()]
    bare = not (m.group("dollar") or m.group("pct") or word)
    year = bare and raw.isdigit() and len(raw) == 4 and YEAR_MIN <= int(raw) <= YEAR_MAX
    unit = UNIT_PERCENT if m.group("pct") else UNIT_PLAIN if bare else UNIT_MONEY
    return Num(value, year, unit)


def parse_numbers(text: str, scale: bool = True) -> list[Num]:
    """The unsigned numbers of the text, left to right, with year flag and unit."""
    found = (_num(m, scale) for m in NUMBER_RE.finditer(text))
    return [n for n in found if n is not None]


def quantities(text: str, scale: bool = True) -> list[Num]:
    """The numbers outside identifier tokens (a date, an invoice number, S-1, 10-K)."""
    out = []
    for m in NUMBER_RE.finditer(text):
        before = text[max(0, m.start() - 2) : m.start()]
        if ID_BEFORE_RE.search(before) or ID_AFTER_RE.match(text, m.end()):
            continue
        number = _num(m, scale)
        if number is not None:
            out.append(number)
    return out


def quantity_match(answer: str, gold: float) -> bool:
    """True when a quantity of the answer is within 1% of the gold."""
    return any(_close(n.value, gold) for n in quantities(MARKER_RE.sub("", answer)))


def _close(value: float, gold: float) -> bool:
    if gold == 0:
        return value == 0
    return abs(value - gold) <= NUMERIC_TOLERANCE * abs(gold)


def strict_gold(answer: str) -> float | None:
    """The single distinct non-year number of a short answer; None for an identifier answer."""
    text = MARKER_RE.sub("", answer)
    if IDENTIFIER_RE.search(text):
        return None
    values = {n.value for n in parse_numbers(text) if not n.is_year}
    if len(values) == 1 and len(answer.split()) <= MAX_GOLD_WORDS:
        return next(iter(values))
    return None


def hedged(answer: str, gold: float, others: Sequence[float] = ()) -> bool:
    """The answer offers the gold and a conflicting figure of the same unit as alternatives."""
    text = MARKER_RE.sub("", answer)
    if not HEDGE_CUE_RE.search(text):
        return False
    numbers = [n for n in quantities(text) if not n.is_year]
    units = {n.unit for n in numbers if _close(n.value, gold)}
    return any(
        n.unit in units
        and not _close(n.value, gold)
        and not any(_close(n.value, o) for o in others)
        for n in numbers
    )


def stated_totals(answer: str) -> list[int]:
    """Row totals an answer states: every "showing X of T rows", then every other "T rows"."""
    showing = [int(m.group(2).replace(",", "")) for m in LIST_SHOWING_RE.finditer(answer)]
    rest = LIST_SHOWING_RE.sub(" ", answer)
    return showing + [int(m.group(1).replace(",", "")) for m in LIST_ROWS_RE.finditer(rest)]


@dataclass(frozen=True)
class Scored:
    """One latest run row scored against its question."""

    gold: float | None
    matched: bool
    hedged: bool
    cited_ok: bool
    cited_gold: int
    cited_n: int
    b_match: bool
    b_cited: bool
    overall: bool
    is_list: bool
    precision: float | None
    recall: float | None
    total_ok: bool


def _opt_float(text: str | None) -> float | None:
    return float(text) if text else None


def _ids(text: str | None) -> set[str]:
    return {i for i in (text or "").split(ID_SEPARATOR) if i}


def _list_scores(
    q: dict[str, str], gold_ids: set[str], cited: set[str], answered: bool, answer: str
) -> tuple[bool, float | None, float | None, bool]:
    if q["kind"] not in SQL_KINDS or not gold_ids:
        return False, None, None, False
    if not all(i.startswith(LATE_PREFIX) for i in gold_ids):
        return False, None, None, False
    listed = {c for c in cited if c.startswith(LATE_PREFIX) and not c.endswith(LIST_SKIP_SUFFIXES)}
    hits = len(listed & gold_ids)
    stated = stated_totals(answer)
    ok = answered and bool(stated) and all(t == len(gold_ids) for t in stated)
    return True, (hits / len(listed) if listed else None), hits / len(gold_ids), ok


def score_row(q: dict[str, str], run: dict[str, str]) -> Scored:
    """Score one run row by the benchmark's rules (strict gold, hedges, citations, lists)."""
    answered = run["outcome"] == ANSWERED
    answer = run["answer"]
    cited, gold_ids = _ids(run["cited_ids"]), _ids(q["gold_ids"])
    two = q["kind"] == "two_source"
    gold = (
        strict_gold(q["gold_answer"]) if q["kind"] in TEN_K_KINDS else _opt_float(q["gold_number"])
    )
    part_b = _opt_float(q.get("part_b_number")) if two else None
    others = () if part_b is None else (part_b,)
    is_hedged = gold is not None and answered and hedged(answer, gold, others)
    matched = gold is not None and answered and quantity_match(answer, gold) and not is_hedged
    b_cited = bool(cited & _ids(q.get("part_b_ids")))
    b_match = (
        two
        and part_b is not None
        and answered
        and quantity_match(answer, part_b)
        and not hedged(answer, part_b, () if gold is None else (gold,))
    )
    cited_ok = bool(cited & gold_ids)
    is_list, precision, recall, total_ok = _list_scores(q, gold_ids, cited, answered, answer)
    overall = two and matched and cited_ok and b_match and b_cited
    return Scored(
        gold, matched, is_hedged, cited_ok, len(cited & gold_ids), len(cited),
        b_match, b_cited, overall, is_list, precision, recall, total_ok,
    )  # fmt: skip


def _rate(k: int, n: int, rate: bool) -> str:
    return f"{k / n:.3f}" if rate else f"{k}/{n}"


def _mean_of(values: list[float]) -> str:
    if not values:
        raise NoRows
    return f"{_mean(values):.3f}"


# metric -> (rows it counts over, flag it counts); "strict" = rows with a strict gold
FLAG_METRICS: dict[str, tuple[str, str]] = {
    "numeric_match": ("strict", "matched"),
    "numeric_match_strict": ("strict", "matched"),
    "hedged": ("strict", "hedged"),
    "citation_correct": ("all", "cited_ok"),
    "total_correct": ("list", "total_ok"),
    "tenk_part_right": ("all", "matched"),
    "tenk_part_cited": ("all", "cited_ok"),
    "erp_part_right": ("all", "b_match"),
    "erp_part_cited": ("all", "b_cited"),
    "both_right_and_cited": ("all", "overall"),
}


def group_metric(group: list[Scored], metric: str, kind: str) -> str:
    """The value of one pending metric over the scored rows of one (kind, arm)."""
    if metric == "citation_precision":
        total = sum(s.cited_n for s in group)
        return f"{sum(s.cited_gold for s in group) / total:.3f}" if total else "nan"
    if metric in ("precision", "recall"):
        values = [getattr(s, metric) for s in group if s.is_list]
        return _mean_of([v for v in values if v is not None])
    population, flag = FLAG_METRICS[metric]
    rows = {
        "all": group,
        "strict": [s for s in group if s.gold is not None],
        "list": [s for s in group if s.is_list],
    }[population]
    if not rows:
        raise NoRows
    as_rate = metric == "numeric_match_strict" or (metric == "citation_correct" and kind == "tenk")
    return _rate(sum(1 for s in rows if getattr(s, flag)), len(rows), as_rate)


def _select(name: str) -> tuple[str, str, str, str]:
    """The questions file, kind, arm and metric a pending claim name stands for."""
    p = name.split(".")
    if p[0] == "core":
        return QUESTIONS, {"10k": "tenk", "sql_list": "sql"}[p[1]], p[2], p[3]
    if p[0] == "two_source":
        return QUESTIONS_TWO, "two_source", p[1], p[2]
    kinds = {"sql": "heldout_sql", "sql_list": "heldout_sql", "anomaly": "heldout_anomaly"}
    return QUESTIONS_HELDOUT, kinds[p[1]], p[2], p[3]


def _cached_rows(root: Path, path: str, cache: dict[str, list[dict[str, str]]]):
    if path not in cache:
        cache[path] = _csv_rows(root / path)
    return cache[path]


def _pending_value(name: str, root: Path, cache: dict) -> str:
    if name.startswith("kg_recomputed."):
        return _kg_recomputed_value(name, root, cache)
    if name == "two_source.questions":
        return str(len(_cached_rows(root, QUESTIONS_TWO, cache)))
    if name == "heldout.companies":
        return str(len({q["ticker"] for q in _cached_rows(root, QUESTIONS_HELDOUT, cache)}))
    if name == "core.10k.numeric_questions_strict":
        rows = _cached_rows(root, QUESTIONS, cache)
        tenk = [q for q in rows if q["kind"] == "tenk"]
        return str(sum(1 for q in tenk if strict_gold(q["gold_answer"]) is not None))
    path, kind, arm, metric = _select(name)
    questions = [q for q in _cached_rows(root, path, cache) if q["kind"] == kind]
    latest = {(r["id"], r["arm"]): r for r in _cached_rows(root, RUNS, cache)}
    group = [score_row(q, latest[q["id"], arm]) for q in questions if (q["id"], arm) in latest]
    if not group:
        raise NoRows
    return group_metric(group, metric, kind)


def pending_values(root: Path) -> dict[str, str]:
    """Map each pending claim name to its recomputed value, missing or unreadable."""
    got: dict[str, str] = {}
    cache: dict[str, list[dict[str, str]]] = {}
    for name, _source in pending_names():
        try:
            got[name] = _pending_value(name, root, cache)
        except (FileNotFoundError, NoRows):
            got[name] = MISSING
        except READ_ERRORS:
            got[name] = UNREADABLE
    return got
