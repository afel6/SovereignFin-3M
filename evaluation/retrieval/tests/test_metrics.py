"""Hand-computed cases for the retrieval metrics."""

import pytest

from evaluation.retrieval.metrics import mrr_at_k, recall_at_k


def test_recall_cutoff_is_inclusive_of_position_k_only():
    """Catches an off-by-one slice (ranked[:k-1] or ranked[:k+1])."""
    assert recall_at_k(["a", "b", "c"], {"c"}, 2) == 0.0
    assert recall_at_k(["a", "b", "c"], {"c"}, 3) == 1.0


def test_mrr_cutoff_is_inclusive_of_position_k_only():
    """Catches an off-by-one slice or a 0-based rank in MRR."""
    assert mrr_at_k(["x", "y", "a"], {"a"}, 2) == 0.0
    assert mrr_at_k(["x", "y", "a"], {"a"}, 3) == pytest.approx(1 / 3)


def test_recall_is_share_of_relevant_set_not_any_hit():
    """Catches a hit-rate implementation that returns 1.0 on any relevant hit."""
    assert recall_at_k(["a", "x", "b"], {"a", "b"}, 1) == 0.5
    assert recall_at_k(["a", "x", "b"], {"a", "b"}, 3) == 1.0
    assert recall_at_k(["a", "x", "b"], {"a", "b", "z"}, 10) == pytest.approx(2 / 3)


def test_mrr_uses_first_relevant_only():
    """Catches an MRR that averages over, or uses the last of, several relevant ids."""
    assert mrr_at_k(["x", "b", "a"], {"a", "b"}, 10) == 0.5


def test_recall_counts_repeated_ranked_id_once():
    """Catches dividing the hit count of the ranked list (with repeats) by the relevant size."""
    assert recall_at_k(["a", "a", "b"], {"a", "b"}, 2) == 0.5


def test_mrr_keeps_list_order_for_ranking():
    """Catches sorting or de-duplicating the ranked list before ranking."""
    assert mrr_at_k(["x", "a"], {"a"}, 10) == 0.5
    assert mrr_at_k(["a", "x"], {"a"}, 10) == 1.0


@pytest.mark.parametrize("metric", [recall_at_k, mrr_at_k])
def test_ranked_shorter_than_k_and_empty_ranked(metric):
    """Catches an IndexError or a padding artefact when ranked is shorter than k."""
    assert metric(["a"], {"a"}, 10) == 1.0
    assert metric([], {"a"}, 10) == 0.0


@pytest.mark.parametrize("metric", [recall_at_k, mrr_at_k])
@pytest.mark.parametrize("k", [0, -1])
def test_k_below_one_is_rejected(metric, k):
    """Catches a silent 0.0 or an empty slice for k < 1."""
    with pytest.raises(ValueError):
        metric(["a"], {"a"}, k)


@pytest.mark.parametrize("metric", [recall_at_k, mrr_at_k])
def test_empty_relevant_is_rejected(metric):
    """Catches a ZeroDivisionError or a silent 0.0 for an empty relevant set."""
    with pytest.raises(ValueError):
        metric(["a"], set(), 5)
