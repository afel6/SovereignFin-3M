"""Answer scoring: number matching, token F1, latency percentiles and a paired bootstrap."""

from __future__ import annotations

import math
import re
import string
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

BOOTSTRAP_RESAMPLES = 10_000
BOOTSTRAP_SEED = 20261125
NUMERIC_TOLERANCE = 0.01
CI_PERCENTILES = (2.5, 97.5)
LATENCY_PERCENTILES = (50, 95)
YEAR_MIN = 1900
YEAR_MAX = 2099
SCALES = {"thousand": 1e3, "million": 1e6, "billion": 1e9}
UNPAIRED = "The two result lists must have the same length."
Z_95 = 1.959963984540054  # two-sided 95% normal quantile
UNIT_PERCENT, UNIT_MONEY, UNIT_PLAIN = "percent", "money", "plain"

MARKER_RE = re.compile(r"\[E?\d+(?:\s*,\s*E?\d+)*\]")
_NUMBER_RE = re.compile(
    r"(?P<dollar>\$)?(?P<num>\d[\d,]*(?:\.\d+)?)"
    r"(?:(?P<pct>%)|\s*\b(?P<scale>thousand|million|billion)\b)?",
    re.IGNORECASE,
)
# Words that present two figures as alternatives ("one source states ..., another source
# reports ..."). ponytail: a fixed cue list; a judge model if hedges take other forms.
HEDGE_CUE_RE = re.compile(
    r"\b(?:one|another|other|a second|a different) "
    r"(?:source|passage|document|filing|report)s?\b"
    r"|\b(?:two|several|multiple) (?:different|conflicting|distinct) "
    r"(?:figures|values|amounts|numbers)\b"
    r"|\bconflicting\b"
    r"|\b(?:sources|figures|values|amounts|numbers) (?:differ|disagree|conflict)\b",
    re.IGNORECASE,
)
# Context of a number inside an identifier token (see quantities).
_ID_BEFORE_RE = re.compile(r"(?:[A-Za-z]|[A-Za-z0-9]-)$")
_ID_AFTER_RE = re.compile(r"-[A-Za-z0-9]")
_ARTICLES = frozenset({"a", "an", "the"})
_PUNCT_TABLE = str.maketrans("", "", string.punctuation)


@dataclass(frozen=True)
class Number:
    """A number found in text; is_year marks a bare four-digit year, unit its kind."""

    value: float
    is_year: bool
    unit: str = UNIT_PLAIN


@dataclass(frozen=True)
class Bootstrap:
    """Paired accuracy difference with its 95% bootstrap interval."""

    diff: float
    low: float
    high: float
    n: int


def strip_markers(text: str) -> str:
    """Remove every citation marker such as [1] or [E1, E2]."""
    return MARKER_RE.sub("", text)


def _one_number(match: re.Match[str], scale: bool) -> Number | None:
    raw = match.group("num")
    if raw.endswith(","):
        raw = raw.rstrip(",")
    try:
        value = float(raw.replace(",", ""))
    except ValueError:
        return None
    word = match.group("scale")
    if scale and word:
        value *= SCALES[word.lower()]
    bare = not (match.group("dollar") or match.group("pct") or word)
    is_year = bare and raw.isdigit() and len(raw) == 4 and YEAR_MIN <= int(raw) <= YEAR_MAX
    unit = UNIT_PERCENT if match.group("pct") else UNIT_PLAIN if bare else UNIT_MONEY
    return Number(value, is_year, unit)


def parse_numbers(text: str, *, scale: bool = True) -> list[Number]:
    """Return the unsigned numbers of the text, left to right."""
    found = (_one_number(m, scale) for m in _NUMBER_RE.finditer(text))
    return [n for n in found if n is not None]


def _close(value: float, gold: float) -> bool:
    if gold == 0:
        return value == 0
    return abs(value - gold) <= NUMERIC_TOLERANCE * abs(gold)


def numeric_match(answer: str, gold: float, *, scale: bool = True) -> bool:
    """True when any number in the answer is within 1% of the gold number."""
    return any(_close(n.value, gold) for n in parse_numbers(strip_markers(answer), scale=scale))


def quantities(text: str, *, scale: bool = True) -> list[Number]:
    """The numbers of the text that are quantities, left to right.

    A number inside an identifier token is left out: one glued to a letter before it ("S-1"
    reads 1 after "S-", "IQ8") or joined by a hyphen to a letter or digit on either side, as in a
    date ("2023-10-18"), an invoice number ("INV-0447") or a form name ("10-K")."""
    out = []
    for match in _NUMBER_RE.finditer(text):
        before = text[max(0, match.start() - 2) : match.start()]
        if _ID_BEFORE_RE.search(before) or _ID_AFTER_RE.match(text, match.end()):
            continue
        number = _one_number(match, scale)
        if number is not None:
            out.append(number)
    return out


def quantity_match(answer: str, gold: float, *, scale: bool = True) -> bool:
    """True when a quantity of the answer (see quantities) is within 1% of the gold number."""
    return any(_close(n.value, gold) for n in quantities(strip_markers(answer), scale=scale))


def hedged(answer: str, gold: float, others: Sequence[float] = ()) -> bool:
    """True when the answer offers the gold figure and a conflicting one as alternatives.

    That is: a hedge cue, a quantity within 1% of the gold, and another non-year quantity of the
    same unit (percent, money or plain) that is close neither to the gold nor to any of `others`
    (the golds of the question's other parts)."""
    text = strip_markers(answer)
    if not HEDGE_CUE_RE.search(text):
        return False
    numbers = [n for n in quantities(text) if not n.is_year]
    units = {n.unit for n in numbers if _close(n.value, gold)}
    known = (gold, *others)
    return any(n.unit in units and not any(_close(n.value, k) for k in known) for n in numbers)


def _tokens(text: str) -> list[str]:
    cleaned = strip_markers(text).lower().translate(_PUNCT_TABLE)
    return [w for w in cleaned.split() if w not in _ARTICLES]


def token_f1(prediction: str, gold: str) -> float:
    """SQuAD-style token F1 between prediction and gold text."""
    pred, ref = _tokens(prediction), _tokens(gold)
    if not pred and not ref:
        return 1.0
    if not pred or not ref:
        return 0.0
    overlap = sum((Counter(pred) & Counter(ref)).values())
    if overlap == 0:
        return 0.0
    precision, recall = overlap / len(pred), overlap / len(ref)
    return 2 * precision * recall / (precision + recall)


def latency_percentiles(values: Sequence[float]) -> tuple[float, float]:
    """Return the p50 and p95 of the values; nan for an empty list."""
    if len(values) == 0:
        return (math.nan, math.nan)
    p50, p95 = np.percentile(np.asarray(values, dtype=float), LATENCY_PERCENTILES)
    return (float(p50), float(p95))


def wilson(hits: int, n: int, z: float = Z_95) -> tuple[float, float]:
    """Wilson score interval of hits/n; nan for n = 0."""
    if n == 0:
        return (math.nan, math.nan)
    p = hits / n
    centre = p + z * z / (2 * n)
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    denominator = 1 + z * z / n
    return ((centre - margin) / denominator, (centre + margin) / denominator)


def mcnemar_exact(only_a: int, only_b: int) -> float:
    """Two-sided exact McNemar p-value from the two discordant counts."""
    n = only_a + only_b
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(only_a, only_b) + 1)) / 2**n
    return min(1.0, 2 * tail)


def paired_bootstrap(
    a: Sequence[bool],
    b: Sequence[bool],
    *,
    resamples: int = BOOTSTRAP_RESAMPLES,
    seed: int = BOOTSTRAP_SEED,
) -> Bootstrap:
    """Bootstrap the mean difference a - b over paired outcomes."""
    if len(a) != len(b):
        raise ValueError(UNPAIRED)
    n = len(a)
    if n == 0:
        return Bootstrap(math.nan, math.nan, math.nan, 0)
    arr_a, arr_b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, size=(resamples, n))
    diffs = arr_a[idx].mean(axis=1) - arr_b[idx].mean(axis=1)
    low, high = np.percentile(diffs, CI_PERCENTILES)
    return Bootstrap(float(arr_a.mean() - arr_b.mean()), float(low), float(high), n)
