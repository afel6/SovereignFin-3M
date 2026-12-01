"""Weighted decision matrix: weights, scores, totals and ranking."""

import pytest

from docs.report.calc import matrix
from docs.report.calc.files import CalcError


def _option(opt_id, **scores):
    return {
        "id": opt_id,
        "name": opt_id,
        "advantages": ["a"],
        "disadvantages": ["d"],
        "scores": {k: {"score": v, "reason": "r"} for k, v in scores.items()},
    }


def _data(weights, options):
    criteria = [{"id": f"c{i}", "name": f"c{i}", "weight": w} for i, w in enumerate(weights)]
    return {"criteria": criteria, "options": options}


def test_weighted_totals_rank_by_weighted_not_raw_scores():
    data = _data([0.6, 0.4], [_option("A", c0=5, c1=1), _option("B", c0=2, c1=5)])
    result = matrix.weighted(data)
    assert [r["id"] for r in result["ranking"]] == ["A", "B"]
    assert result["ranking"][0]["total"] == pytest.approx(3.4)
    assert result["ranking"][1]["total"] == pytest.approx(3.2)
    assert result["winner"] == "A"


def test_float_weights_that_sum_to_one_are_accepted():
    options = [_option("A", **{f"c{i}": 3 for i in range(10)})]
    result = matrix.weighted(_data([0.1] * 10, options))
    assert result["ranking"][0]["total"] == pytest.approx(3.0)


@pytest.mark.parametrize(
    ("weights", "options"),
    [
        ([0.5, 0.4], [_option("A", c0=3, c1=3)]),
        ([0.5, 0.5], [_option("A", c0=6, c1=3)]),
        ([0.5, 0.5], [_option("A", c0=0, c1=3)]),
        ([0.5, 0.5], [_option("A", c0=3)]),
        ([1.2, -0.2], [_option("A", c0=3, c1=3)]),
        ([0.5, 0.5], [_option("A", c0=2.5, c1=3)]),
    ],
    ids=["sum-0.9", "score-6", "score-0", "missing-score", "negative-weight", "half-score"],
)
def test_bad_matrix_is_refused(weights, options):
    with pytest.raises(CalcError):
        matrix.weighted(_data(weights, options))


def test_a_tie_is_ranked_in_input_order():
    data = _data([0.5, 0.5], [_option("A", c0=3, c1=3), _option("B", c0=3, c1=3)])
    assert [r["id"] for r in matrix.weighted(data)["ranking"]] == ["A", "B"]


def test_render_shows_weights_scores_and_totals():
    data = _data([0.6, 0.4], [_option("A", c0=5, c1=1), _option("B", c0=2, c1=5)])
    text = matrix.render(matrix.weighted(data), data)
    assert "0.6 × 5 + 0.4 × 1 = 3.40" in text
    assert "| 1 | A |" in text


@pytest.mark.parametrize(
    "data",
    [
        _data([1.0], []),
        _data([1.0], [{**_option("A", c0=3), "name": 5}]),
        _data([1.0], [{**_option("A", c0=3), "scores": {"c0": {"score": 3}}}]),
        {**_data([1.0], [_option("A", c0=3)]), "scale": 7},
    ],
    ids=["no-options", "name-number", "score-without-reason", "scale-number"],
)
def test_a_bad_matrix_file_is_refused_in_one_line(data):
    with pytest.raises(CalcError, match="matrix.json"):
        matrix.weighted(data)
