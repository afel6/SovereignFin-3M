"""Answer-scoring metrics: numeric match within 1 %, SQuAD token F1, latency percentiles."""

import pytest

from evaluation.benchmark.metrics import latency_percentiles, numeric_match, token_f1

BILLION_AND_A_FIFTH = 1_200_000_000


@pytest.mark.parametrize(
    ("answer", "gold", "expected"),
    [
        ("Revenue was $1.2 billion.", BILLION_AND_A_FIFTH, True),
        ("about 1.21 billion", BILLION_AND_A_FIFTH, True),
        ("1.25 billion", BILLION_AND_A_FIFTH, False),
        ("$1,200 million", BILLION_AND_A_FIFTH, True),
        ("1.2 million", BILLION_AND_A_FIFTH, False),
        ("margin of 12%", 12, True),
        ("it was 12.", 12, True),
        ("revenue is unknown", 12, False),
        ("0", 0, True),
        ("0.5", 0, False),
        ("3 and 12 and 40", 12, True),
        ("1.2 BILLION", BILLION_AND_A_FIFTH, True),
        ("12 thousand", 12_000, True),
        ("101", 100, True),
        (".5", 0.5, True),
        (".5", 5, False),
        ("$.50", 0.5, True),
        ("No.5", 5, True),
    ],
)
def test_numeric_match(answer: str, gold: float, expected: bool) -> None:
    assert numeric_match(answer, gold) is expected


@pytest.mark.parametrize(
    ("prediction", "gold", "expected"),
    [
        ("net income rose", "net income rose", 1.0),
        ("alpha beta", "gamma delta", 0.0),
        ("the cat sat", "cat sat down", 0.8),
        ("Cat, SAT!", "cat sat", 1.0),
        ("a b b", "b", 2 / 3),
        ("", "", 1.0),
        ("", "x", 0.0),
        ("x", "", 0.0),
    ],
)
def test_token_f1(prediction: str, gold: str, expected: float) -> None:
    assert token_f1(prediction, gold) == pytest.approx(expected)


def test_latency_percentiles_interpolate_linearly() -> None:
    assert latency_percentiles([10, 20, 30, 40, 50]) == (30.0, 48.0)


def test_latency_percentiles_of_one_value() -> None:
    assert latency_percentiles([100]) == (100.0, 100.0)
