"""Answer-scoring metrics for the benchmark: numeric match, SQuAD token F1, latency percentiles."""

import re
import string
from collections import Counter

import numpy as np

RELATIVE_TOLERANCE = 0.01  # a parsed number matches when it is within 1 % of the gold value
SCALE_WORDS = {"thousand": 1e3, "million": 1e6, "billion": 1e9}
P50, P95 = 50, 95
ARTICLES = frozenset({"a", "an", "the"})

# A number with optional "$" and "," groups; a full stop with no digit after it is not part of it.
# It may start with its decimal point (not one that ends a word or a number, as in "No.5"), carry a
# trailing "%" or be followed by a scale word.
NUMBER = re.compile(
    r"\$?(?P<value>\d[\d,]*(?:\.\d+)?|(?<![\w.])\.\d+)"
    r"(?:\s*%|\s+(?P<scale>thousand|million|billion)\b)?",
    re.IGNORECASE,
)
PUNCTUATION = str.maketrans("", "", string.punctuation)


def _numbers(answer: str) -> list[float]:
    """Every number in the answer, scaled by a following thousand/million/billion."""
    values = []
    for match in NUMBER.finditer(answer):
        value = float(match["value"].replace(",", ""))
        scale = match["scale"]
        values.append(value * SCALE_WORDS[scale.lower()] if scale else value)
    return values


def numeric_match(answer: str, gold: float) -> bool:
    """True when any number in the answer is within 1 % of gold (exactly 0 when gold is 0)."""
    return any(abs(x - gold) <= RELATIVE_TOLERANCE * abs(gold) for x in _numbers(answer))


def _tokens(text: str) -> list[str]:
    """SQuAD normalization: lowercase, no punctuation, no articles, split on whitespace."""
    words = text.lower().translate(PUNCTUATION).split()
    return [word for word in words if word not in ARTICLES]


def token_f1(prediction: str, gold: str) -> float:
    """SQuAD-style F1 of the multiset token overlap between prediction and gold."""
    predicted, expected = _tokens(prediction), _tokens(gold)
    if not predicted or not expected:
        return float(predicted == expected)
    same = sum((Counter(predicted) & Counter(expected)).values())
    if same == 0:
        return 0.0
    precision, recall = same / len(predicted), same / len(expected)
    return 2 * precision * recall / (precision + recall)


def latency_percentiles(values: list[float]) -> tuple[float, float]:
    """p50 and p95 of the values (numpy.percentile, linear interpolation)."""
    p50, p95 = np.percentile(values, [P50, P95])
    return float(p50), float(p95)
