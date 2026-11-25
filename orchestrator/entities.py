"""Link company mentions in a question to tickers from the closed reference list.

The list lives in ``data_pipeline/reference/tickers.csv``. A mention is a company
name, an alias, or a ticker symbol; only tickers from that list are ever returned.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path

TICKERS_CSV: Path = (
    Path(__file__).resolve().parents[1] / "data_pipeline" / "reference" / "tickers.csv"
)

# Names that are also common words: they match only when written exactly like this.
CASE_SENSITIVE_ALIASES = frozenset(
    {"Alphabet", "Delta", "Meta", "Sands", "Visa", "Lilly", "ICE", "HP"}
)
MAX_TICKERS = 3
MIN_BARE_SYMBOL_CHARS = 2
ALIAS_SEPARATOR = "|"

_RAW_BOUNDARY_BEFORE = r"(?<![A-Za-z0-9])"
_RAW_BOUNDARY_AFTER = r"(?![A-Za-z0-9])"
_FOLDED_BOUNDARY_BEFORE = r"(?<![a-z0-9])"
_FOLDED_BOUNDARY_AFTER = r"(?![a-z0-9])"
_SUFFIX_RE = re.compile(r"[,\s]+(?:inc|corp|corporation|co|ltd|plc|llc)\.?$")


@dataclass(frozen=True)
class Company:
    """One company of the reference list."""

    ticker: str
    company_name: str
    aliases: tuple[str, ...]


@dataclass(frozen=True)
class Linked:
    """Tickers found in a text, in first-mention order."""

    tickers: tuple[str, ...]
    truncated: bool


@dataclass(frozen=True)
class _Matchers:
    """Compiled patterns: each pair is (ticker, pattern)."""

    raw: tuple[tuple[str, re.Pattern[str]], ...]
    folded: tuple[tuple[str, re.Pattern[str]], ...]
    symbol_upper: tuple[tuple[str, re.Pattern[str]], ...]
    symbol_mixed: tuple[tuple[str, re.Pattern[str]], ...]


@cache
def companies() -> tuple[Company, ...]:
    """Return every company of the reference list, in file order."""
    with TICKERS_CSV.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    return tuple(
        Company(
            ticker=row["ticker"].strip(),
            company_name=row["company_name"].strip(),
            aliases=tuple(a.strip() for a in row["aliases"].split(ALIAS_SEPARATOR) if a.strip()),
        )
        for row in rows
        if row["ticker"].strip()
    )


def _names(company: Company) -> tuple[str, ...]:
    """Distinct names of a company: its legal name and its aliases."""
    return tuple(dict.fromkeys((company.company_name, *company.aliases)))


def _symbol_body(symbol: str) -> str:
    """Regex for a symbol where "-" also matches ".", e.g. BRK-A and BRK.A."""
    return "[-.]".join(re.escape(part) for part in symbol.split("-"))


def _build_matchers() -> _Matchers:
    raw, folded, upper, mixed = [], [], [], []
    for company in companies():
        ticker = company.ticker
        for name in _names(company):
            if name in CASE_SENSITIVE_ALIASES:
                pattern = _RAW_BOUNDARY_BEFORE + re.escape(name) + _RAW_BOUNDARY_AFTER
                raw.append((ticker, re.compile(pattern)))
            elif name.casefold().strip():
                pattern = (
                    _FOLDED_BOUNDARY_BEFORE + re.escape(name.casefold()) + _FOLDED_BOUNDARY_AFTER
                )
                folded.append((ticker, re.compile(pattern)))
        body = _symbol_body(ticker)
        dollar = _RAW_BOUNDARY_BEFORE + r"\$" + body + _RAW_BOUNDARY_AFTER
        if len(ticker) < MIN_BARE_SYMBOL_CHARS:
            upper.append((ticker, re.compile(dollar)))
            mixed.append((ticker, re.compile(dollar)))
        else:
            bare = _RAW_BOUNDARY_BEFORE + r"\$?" + body + _RAW_BOUNDARY_AFTER
            upper.append((ticker, re.compile(dollar)))
            mixed.append((ticker, re.compile(bare)))
    return _Matchers(tuple(raw), tuple(folded), tuple(upper), tuple(mixed))


@cache
def _matchers() -> _Matchers:
    return _build_matchers()


def _fold_with_map(text: str) -> tuple[str, list[int]]:
    """Casefold text char by char; return it with each folded char's original index."""
    folded: list[str] = []
    index_map: list[int] = []
    for position, char in enumerate(text):
        piece = char.casefold()
        folded.append(piece)
        index_map.extend([position] * len(piece))
    return "".join(folded), index_map


def _first_positions(text: str) -> dict[str, int]:
    """Earliest match position (in the original text) per ticker."""
    matchers = _matchers()
    folded, index_map = _fold_with_map(text)
    symbols = matchers.symbol_upper if text.isupper() else matchers.symbol_mixed
    found: dict[str, int] = {}

    def note(ticker: str, position: int) -> None:
        if ticker not in found or position < found[ticker]:
            found[ticker] = position

    for ticker, pattern in (*matchers.raw, *symbols):
        match = pattern.search(text)
        if match:
            note(ticker, match.start())
    for ticker, pattern in matchers.folded:
        match = pattern.search(folded)
        if match:
            note(ticker, index_map[match.start()])
    return found


def link(text: str) -> Linked:
    """Find the companies a text mentions, as tickers in first-mention order."""
    order = {company.ticker: i for i, company in enumerate(companies())}
    found = _first_positions(text)
    ranked = sorted(found, key=lambda ticker: (found[ticker], order[ticker]))
    return Linked(tickers=tuple(ranked[:MAX_TICKERS]), truncated=len(ranked) > MAX_TICKERS)


def strip_suffix(name: str) -> str:
    """Casefold a name and drop one trailing legal suffix such as "Inc." or "Corp"."""
    return _SUFFIX_RE.sub("", name.casefold().strip(), count=1).strip()


@cache
def _known_keys() -> tuple[frozenset[str], frozenset[str]]:
    """Casefolded symbols/names, and suffix-stripped names, of the reference list."""
    exact: set[str] = set()
    stripped: set[str] = set()
    for company in companies():
        exact.add(company.ticker.casefold())
        for name in _names(company):
            exact.add(name.casefold())
            stripped.add(strip_suffix(name))
    return frozenset(exact), frozenset(stripped)


def resolves(name: str) -> bool:
    """Tell whether a name refers to a company of the reference list."""
    if link(name).tickers:
        return True
    exact, stripped = _known_keys()
    key = name.strip().removeprefix("$").casefold()
    if key in exact or key.replace(".", "-") in exact:
        return True
    return strip_suffix(name) in stripped


def unknown_names(question: str, names: Sequence[str]) -> list[str]:
    """Names written in the question that match no company of the list."""
    unknown: list[str] = []
    for name in names:
        if name.strip() and name in question and name not in unknown and not resolves(name):
            unknown.append(name)
    return unknown


def named_in(name: str, texts: Sequence[str]) -> bool:
    """Tell whether the name, without its legal suffix, appears in any of the texts."""
    stem = strip_suffix(name)
    return bool(stem) and any(stem in text.casefold() for text in texts)
