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

MARKER_RE = re.compile(r"\[E?\d+(?:\s*,\s*E?\d+)*\]")
_NUMBER_RE = re.compile(
    r"(?P<dollar>\$)?(?P<num>\d[\d,]*(?:\.\d+)?)"
    r"(?:(?P<pct>%)|\s*\b(?P<scale>thousand|million|billion)\b)?",
    re.IGNORECASE,
)
_ARTICLES = frozenset({"a", "an", "the"})
_PUNCT_TABLE = str.maketrans("", "", string.punctuation)


@dataclass(frozen=True)
class Number:
    """A number found in text; is_year marks a bare four-digit year."""

    value: float
    is_year: bool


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
    return Number(value, is_year)


def parse_numbers(text: str, *, scale: bool = True) -> list[Number]:
    """Return the unsigned numbers of the text, left to right."""
    found = (_one_number(m, scale) for m in _NUMBER_RE.finditer(text))
    return [n for n in found if n is not None]


def numeric_match(answer: str, gold: float, *, scale: bool = True) -> bool:
    """True when any number in the answer is within 1% of the gold number."""
    for number in parse_numbers(strip_markers(answer), scale=scale):
        if gold == 0:
            if number.value == 0:
                return True
        elif abs(number.value - gold) <= NUMERIC_TOLERANCE * abs(gold):
            return True
    return False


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
