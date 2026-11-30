"""Tests for rdl_engine/metrics.py against sklearn and hand-computed values."""

import numpy as np
import pytest
from sklearn.metrics import average_precision_score, roc_auc_score

from rdl_engine.metrics import (
    Bootstrap,
    alert_weights,
    average_precision,
    bootstrap_mean_aps,
    budget_ceiling,
    budget_recall,
    mean_ap,
    paired_bootstrap,
    percentile_interval,
    roc_auc,
    verdict,
    weighted_average_precision,
)

SEEDS = [0, 1, 2, 3, 4]
SAMPLES = 200


def _random_case(seed, *, levels=6, n=300):
    rng = np.random.default_rng(seed)
    scores = rng.integers(0, levels, n).astype(float)
    y = (rng.random(n) < 0.2).astype(np.int8)
    return y, scores


def _months(*labels):
    return np.array(labels)


# ------------------------------------------------------------------ ranking


@pytest.mark.parametrize("seed", SEEDS)
def test_average_precision_matches_sklearn_with_ties(seed):
    """Fails if tied scores are ranked in input order instead of as one threshold."""
    y, scores = _random_case(seed)
    assert average_precision(y, scores) == pytest.approx(average_precision_score(y, scores))


@pytest.mark.parametrize("seed", SEEDS)
def test_average_precision_matches_sklearn_without_ties(seed):
    """Fails if the precision-recall sum is wrong on continuous scores."""
    y, _ = _random_case(seed)
    scores = np.random.default_rng(seed + 100).random(len(y))
    assert average_precision(y, scores) == pytest.approx(average_precision_score(y, scores))


def test_average_precision_hand_cases():
    """Fails if AP is not mean precision at each positive (5/6) or ties are not pooled (0.5)."""
    y = np.array([1, 0, 1, 0])
    assert average_precision(y, np.array([0.9, 0.8, 0.7, 0.1])) == pytest.approx(5 / 6)
    assert average_precision(np.array([1, 0]), np.array([0.5, 0.5])) == pytest.approx(0.5)


@pytest.mark.parametrize("seed", SEEDS)
def test_roc_auc_matches_sklearn_with_ties(seed):
    """Fails if ties are not given half credit."""
    y, scores = _random_case(seed)
    assert roc_auc(y, scores) == pytest.approx(roc_auc_score(y, scores))


def test_roc_auc_hand_cases():
    """Fails if perfect, reversed or fully tied scores do not give 1, 0 and 0.5."""
    y = np.array([0, 0, 1, 1])
    assert roc_auc(y, np.array([0.1, 0.2, 0.8, 0.9])) == pytest.approx(1.0)
    assert roc_auc(y, np.array([0.9, 0.8, 0.2, 0.1])) == pytest.approx(0.0)
    assert roc_auc(y, np.zeros(4)) == pytest.approx(0.5)


# ------------------------------------------------------------ alert_weights


def test_alert_weights_k_is_ceil_of_share_times_n():
    """Fails if k is floor(share * n) or rounded: n=201 at 0.005 must give 2 slots."""
    scores = np.random.default_rng(0).permutation(201).astype(float)
    weights = alert_weights(scores, _months(*["2023-01"] * 201), share=0.005)
    assert weights.dtype == np.float64
    assert weights.sum() == pytest.approx(2.0)
    assert set(np.flatnonzero(weights == 1.0)) == set(np.argsort(scores)[-2:])


def test_alert_weights_tie_at_the_boundary_shares_slots():
    """Fails if ties at the boundary all get a slot, none gets one, or input order decides."""
    scores = np.array([5.0, 3.0, 3.0, 3.0, 1.0, 1.0, 1.0, 1.0])
    weights = alert_weights(scores, _months(*["m"] * 8), share=0.25)
    assert weights == pytest.approx([1, 1 / 3, 1 / 3, 1 / 3, 0, 0, 0, 0])


def test_alert_weights_larger_tie_over_several_slots():
    """Fails if remaining slots are not divided by the tie size (3 slots / 5 tied = 0.6)."""
    scores = np.array([3.0, 2.0, 2.0, 2.0, 2.0, 2.0, 1.0, 1.0])
    weights = alert_weights(scores, _months(*["m"] * 8), share=0.5)
    assert weights == pytest.approx([1, 0.6, 0.6, 0.6, 0.6, 0.6, 0, 0])


def test_alert_weights_all_tied():
    """Fails if a month where every score ties does not split the slots equally."""
    weights = alert_weights(np.ones(4), _months(*["m"] * 4), share=0.25)
    assert weights == pytest.approx([0.25] * 4)


def test_alert_weights_months_are_separate_and_keep_input_order():
    """Fails if months share one ranking, or weights are returned in another order."""
    months = _months("A", "B", "A", "B", "A", "B", "A", "B", "B", "B", "B", "B")
    scores = np.array([0.9, 0.05, 0.8, 0.1, 0.7, 0.15, 0.6, 0.2, 0.25, 0.3, 0.35, 0.4])
    weights = alert_weights(scores, months, share=0.25)  # A: n=4, k=1; B: n=8, k=2
    expected = np.zeros(12)
    expected[[0, 10, 11]] = 1.0
    assert weights == pytest.approx(expected)


def test_alert_weights_sum_to_k_per_month_with_ties():
    """Fails if ties change the number of alerts a month is allowed."""
    rng = np.random.default_rng(3)
    scores = rng.integers(0, 4, 90).astype(float)
    months = np.array(["A"] * 40 + ["B"] * 50)
    weights = alert_weights(scores, months, share=0.1)
    assert weights[months == "A"].sum() == pytest.approx(4.0)
    assert weights[months == "B"].sum() == pytest.approx(5.0)
    assert weights.min() >= 0.0 and weights.max() <= 1.0


# ---------------------------------------------------------- budget recall


def test_budget_recall_hand_computed_with_ties():
    """Fails if tied positives get full or zero credit: (1 + 1/3) / 2 = 2/3."""
    y = np.array([1, 0, 1, 0, 0, 0, 0, 0])
    scores = np.array([0.9, 0.5, 0.5, 0.5, 0.1, 0.1, 0.1, 0.1])
    assert budget_recall(y, scores, _months(*["m"] * 8), share=0.25) == pytest.approx(2 / 3)


def test_budget_recall_pools_months():
    """Fails if recall is averaged per month instead of pooled: (4/3) / 3 = 4/9."""
    y = np.array([1, 0, 1, 0, 0, 0, 0, 0, 0, 1, 0, 0])
    scores = np.array([0.9, 0.5, 0.5, 0.5, 0.1, 0.1, 0.1, 0.1, 0.8, 0.1, 0.1, 0.1])
    months = _months(*["A"] * 8, *["B"] * 4)
    assert budget_recall(y, scores, months, share=0.25) == pytest.approx(4 / 9)


def test_budget_ceiling_limited_by_slots():
    """Fails if the ceiling ignores that k slots cannot catch more than k positives."""
    y = np.array([1, 1, 1, 1, 0, 0, 0, 0])
    assert budget_ceiling(y, _months(*["m"] * 8), share=0.25) == pytest.approx(0.5)


def test_budget_ceiling_limited_by_positives_and_pooled():
    """Fails if a month with fewer positives than slots, or the pooling, is wrong."""
    y = np.array([1, 1, 1, 1, 0, 0, 0, 0, 1, 0, 0, 0])
    months = _months(*["A"] * 8, *["B"] * 4)
    assert budget_ceiling(y, months, share=0.25) == pytest.approx(3 / 5)
    assert budget_ceiling(np.array([1, 0, 0, 0]), _months(*["m"] * 4), share=0.5) == 1.0


# -------------------------------------------------------------- bootstrap


def _bootstrap_case(seed=0, n=200):
    rng = np.random.default_rng(seed)
    y = (rng.random(n) < 0.3).astype(np.int8)
    worse = [rng.random(n) for _ in range(2)]
    better = [y + 0.1 * rng.random(n) for _ in range(2)]
    return y, worse, better


def test_bootstrap_identical_scores_give_zero():
    """Fails if the diff is not computed on the same resampled rows for both lists."""
    y, worse, _ = _bootstrap_case()
    result = paired_bootstrap(y, worse, [s.copy() for s in worse], samples=SAMPLES)
    assert (result.diff, result.low, result.high) == (0.0, 0.0, 0.0)
    assert verdict(result) == "includes zero"


def test_bootstrap_better_model_has_positive_interval():
    """Fails if the sign of the diff is reversed or the interval ignores the resamples."""
    y, worse, better = _bootstrap_case()
    result = paired_bootstrap(y, worse, better, samples=SAMPLES)
    assert result.low > 0.0
    assert result.low <= result.high
    assert verdict(result) == "above zero"
    reverse = paired_bootstrap(y, better, worse, samples=SAMPLES)
    assert reverse.high < 0.0
    assert verdict(reverse) == "below zero"


def test_bootstrap_diff_is_mean_ap_difference_on_all_items():
    """Fails if the point estimate averages over resamples or seeds the wrong way round."""
    y, worse, better = _bootstrap_case(seed=2)
    expected = np.mean([average_precision_score(y, s) for s in better]) - np.mean(
        [average_precision_score(y, s) for s in worse]
    )
    assert paired_bootstrap(y, worse, better, samples=SAMPLES).diff == pytest.approx(expected)


def test_bootstrap_seed_controls_the_result():
    """Fails if the resampling ignores the seed, or is not repeatable."""
    y, worse, better = _bootstrap_case()
    first = paired_bootstrap(y, worse, better, samples=SAMPLES, seed=7)
    again = paired_bootstrap(y, worse, better, samples=SAMPLES, seed=7)
    other = paired_bootstrap(y, worse, better, samples=SAMPLES, seed=8)
    assert first == again
    assert (first.low, first.high) != (other.low, other.high)
    assert first.diff == other.diff


def test_bootstrap_redraws_resamples_without_positives():
    """Fails if a resample with no positive yields NaN into the interval."""
    y = np.array([1, 0, 0, 0, 0])
    a = [np.array([0.1, 0.2, 0.3, 0.4, 0.5])]
    b = [np.array([0.9, 0.1, 0.2, 0.3, 0.4])]
    result = paired_bootstrap(y, a, b, samples=SAMPLES)
    assert np.isfinite([result.diff, result.low, result.high]).all()


# ---------------------------------------------------------------- verdict


@pytest.mark.parametrize(
    ("boot", "expected"),
    [
        (Bootstrap(0.1, 0.01, 0.2), "above zero"),
        (Bootstrap(-0.1, -0.2, -0.01), "below zero"),
        (Bootstrap(0.0, -0.1, 0.1), "includes zero"),
        (Bootstrap(0.1, 0.0, 0.2), "includes zero"),
        (Bootstrap(-0.1, -0.2, 0.0), "includes zero"),
    ],
)
def test_verdict(boot, expected):
    """Fails if the rule is not low > 0, high < 0, else includes zero (strict bounds)."""
    assert verdict(boot) == expected


# ------------------------------------------------- weighted AP and shared resamples


def _repeat_ap(y, scores, counts):
    return average_precision(np.repeat(y, counts), np.repeat(scores, counts))


@pytest.mark.parametrize("seed", SEEDS)
def test_weighted_ap_equals_ap_of_the_repeated_rows_with_ties_and_zeros(seed):
    """Fails if ties are split by row order, or a zero count still counts as a row."""
    y, scores = _random_case(seed, levels=4, n=120)
    counts = np.random.default_rng(seed + 50).integers(0, 4, len(y))
    assert weighted_average_precision(y, scores, counts) == pytest.approx(
        _repeat_ap(y, scores, counts)
    )


def test_weighted_ap_zero_count_row_is_absent_from_the_ranking():
    """Fails if a zero-count top-scored negative still lowers the precision of later rows."""
    y = np.array([0, 1])
    scores = np.array([0.9, 0.5])
    assert weighted_average_precision(y, scores, np.array([0, 1])) == pytest.approx(1.0)


def test_weighted_ap_is_zero_when_no_positive_has_a_count():
    """Fails if positives with zero counts (or an empty sample) give NaN or a non-zero AP."""
    y = np.array([1, 0, 1, 0])
    scores = np.array([0.9, 0.8, 0.7, 0.1])
    assert weighted_average_precision(y, scores, np.array([0, 2, 0, 1])) == 0.0
    assert weighted_average_precision(y, scores, np.zeros(4, dtype=int)) == 0.0


def _bootstrap_reference(y, models, samples, seed):
    rng = np.random.default_rng(seed)
    out = np.empty((len(models), samples))
    for i in range(samples):
        idx = rng.integers(0, len(y), size=len(y))
        while not y[idx].any():
            idx = rng.integers(0, len(y), size=len(y))
        for m, arrays in enumerate(models):
            out[m, i] = np.mean([average_precision(y[idx], a[idx]) for a in arrays])
    return out


def test_bootstrap_mean_aps_shape_and_values_follow_the_seeded_draws():
    """Fails if resamples come from another draw order or models average the wrong arrays."""
    y, worse, better = _bootstrap_case(seed=4, n=60)
    models = [worse, better, worse[:1]]
    got = bootstrap_mean_aps(y, models, samples=25, seed=3)
    assert got.shape == (3, 25)
    assert got == pytest.approx(_bootstrap_reference(y, models, 25, 3))


def test_bootstrap_mean_aps_models_share_resamples_and_seed_repeats():
    """Fails if each model draws its own resamples, or the seed is ignored."""
    y, worse, _ = _bootstrap_case(seed=1, n=80)
    twin = bootstrap_mean_aps(y, [worse, [s.copy() for s in worse]], samples=30, seed=5)
    assert np.array_equal(twin[0], twin[1])
    again = bootstrap_mean_aps(y, [worse], samples=30, seed=5)
    other = bootstrap_mean_aps(y, [worse], samples=30, seed=6)
    assert np.array_equal(again[0], twin[0])
    assert not np.array_equal(again, other)


def test_bootstrap_mean_aps_redraws_resamples_without_a_positive():
    """Fails if an empty-positive resample is kept instead of redrawn (draw order matters)."""
    y = np.array([1, 0, 0, 0, 0])
    models = [[np.array([0.1, 0.2, 0.3, 0.4, 0.5])]]
    got = bootstrap_mean_aps(y, models, samples=40, seed=2)
    assert got == pytest.approx(_bootstrap_reference(y, models, 40, 2))


def test_bootstrap_mean_aps_needs_a_positive():
    """Fails if an all-negative label vector loops forever or returns an array."""
    with pytest.raises(ValueError):
        bootstrap_mean_aps(np.zeros(5), [[np.arange(5.0)]], samples=3)


def test_percentile_interval_uses_2_5_and_97_5_and_passes_the_point_through():
    """Fails if the tails are another pair, or the point is replaced by the median."""
    values = np.random.default_rng(0).random(500)
    interval = percentile_interval(values, 0.123)
    low, high = np.percentile(values, [2.5, 97.5])
    assert interval.point == 0.123
    assert (interval.low, interval.high) == pytest.approx((low, high), rel=1e-9)


def test_mean_ap_is_the_mean_over_the_arrays():
    """Fails if it takes the AP of the averaged scores or only the first array."""
    y = np.array([1, 0, 1, 0])
    a, b = np.array([0.9, 0.8, 0.7, 0.1]), np.array([0.1, 0.9, 0.2, 0.8])
    expected = (average_precision_score(y, a) + average_precision_score(y, b)) / 2
    assert mean_ap(y, [a, b]) == pytest.approx(expected)
