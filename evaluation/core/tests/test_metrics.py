"""Tests for the pure scoring helpers of the core benchmark."""

import dataclasses
import math

import numpy as np
import pytest

from evaluation.core import metrics


def values(text, **kw):
    return [n.value for n in metrics.parse_numbers(text, **kw)]


# --- markers -----------------------------------------------------------------


def test_marker_re_finds_every_marker_form():
    text = "a [1] b [1, 2] c [E3] d [E1, E2] e [E1][E2]"
    assert [m.group(0) for m in metrics.MARKER_RE.finditer(text)] == [
        "[1]",
        "[1, 2]",
        "[E3]",
        "[E1, E2]",
        "[E1]",
        "[E2]",
    ]


@pytest.mark.parametrize("text", ["[abc]", "[1", "[E]", "[]", "1]"])
def test_marker_re_ignores_non_markers(text):
    assert metrics.MARKER_RE.search(text) is None


def test_strip_markers_removes_only_markers():
    assert metrics.strip_markers("x[1][E2]y") == "xy"
    assert metrics.strip_markers("Sales [E1, E2] rose [abc]") == "Sales  rose [abc]"


# --- parse_numbers -----------------------------------------------------------


def test_number_is_frozen():
    number = metrics.Number(1.0, False)
    with pytest.raises(dataclasses.FrozenInstanceError):
        number.value = 2.0  # type: ignore[misc]


def test_parse_numbers_sign_is_ignored():
    assert values("loss of -5") == [5.0]
    assert values("(1,234)") == [1234.0]


def test_parse_numbers_commas_decimals_dollar_and_order():
    assert values("$1,234.56 then 7 then 0.5") == [1234.56, 7.0, 0.5]


def test_parse_numbers_trailing_full_stop_is_not_part_of_number():
    assert values("It was 12.") == [12.0]
    assert values("It was 12. Then 3.5.") == [12.0, 3.5]


def test_parse_numbers_scale_words():
    assert values("3.5 billion") == [3.5e9]
    assert values("2 million") == [2e6]
    assert values("4 thousand") == [4000.0]
    assert values("$2   MILLION") == [2e6]
    assert values("5 Billion and 1 thousand") == [5e9, 1000.0]


def test_parse_numbers_scale_word_must_be_whole_word():
    assert values("3 millions") == [3.0]
    assert values("3 thousandth") == [3.0]


def test_parse_numbers_scale_false_ignores_word():
    assert values("3.5 billion", scale=False) == [3.5]


def test_parse_numbers_percent_is_never_scaled():
    assert values("5%") == [5.0]
    assert values("5% million") == [5.0]


def test_parse_numbers_no_numbers():
    assert metrics.parse_numbers("no digits here") == []
    assert metrics.parse_numbers("") == []


@pytest.mark.parametrize("text", ["2023", "1900", "2099", "in 2023."])
def test_is_year_true_for_bare_year(text):
    numbers = metrics.parse_numbers(text)
    assert [n.is_year for n in numbers] == [True]


@pytest.mark.parametrize(
    "text",
    [
        "2,023",
        "$2023",
        "2023%",
        "2023.0",
        "2023 million",
        "1899",
        "2100",
        "12",
        "20230",
    ],
)
def test_is_year_false_otherwise(text):
    numbers = metrics.parse_numbers(text)
    assert numbers
    assert not any(n.is_year for n in numbers)


def test_is_year_false_for_scaled_year_even_without_scaling():
    assert [n.is_year for n in metrics.parse_numbers("2023 million", scale=False)] == [False]


# --- numeric_match -----------------------------------------------------------


def test_numeric_match_exact_and_tolerance_edges():
    assert metrics.numeric_match("It was 100", 100)
    assert metrics.numeric_match("It was 101", 100)
    assert metrics.numeric_match("It was 99", 100)
    assert not metrics.numeric_match("It was 101.5", 100)
    assert not metrics.numeric_match("It was 98.9", 100)


def test_numeric_match_gold_zero_needs_exact_zero():
    assert metrics.numeric_match("0", 0)
    assert not metrics.numeric_match("0.001", 0)
    assert not metrics.numeric_match("5", 0)


def test_numeric_match_any_number_counts_years_included():
    assert metrics.numeric_match("In 2023 sales were 50 and 100", 100)
    assert metrics.numeric_match("In 2023 sales were 50", 2023)


def test_numeric_match_no_number_is_false():
    assert not metrics.numeric_match("nothing here", 5)
    assert not metrics.numeric_match("nothing here", 0)


def test_numeric_match_markers_are_not_numbers():
    assert not metrics.numeric_match("see [1]", 1)
    assert not metrics.numeric_match("see [E3]", 3)
    assert not metrics.numeric_match("see [1, 2]", 2)
    assert metrics.numeric_match("sales 7 [1]", 7)


def test_numeric_match_scale_and_scale_blind():
    assert metrics.numeric_match("5 million", 5e6)
    assert not metrics.numeric_match("5 million", 5)
    assert metrics.numeric_match("5 million", 5, scale=False)
    assert not metrics.numeric_match("5 million", 5e6, scale=False)


def test_numeric_match_sign_is_ignored():
    assert metrics.numeric_match("loss of -5", 5)


# --- token_f1 ----------------------------------------------------------------


def test_token_f1_drops_articles_case_and_punctuation():
    assert metrics.token_f1("The cat", "cat") == 1.0
    assert metrics.token_f1("An apple, a day!", "apple day") == 1.0
    assert metrics.token_f1("CAT.", "cat") == 1.0
    assert metrics.token_f1("it's", "its") == 1.0


def test_token_f1_strips_markers():
    assert metrics.token_f1("cat [1]", "cat") == 1.0
    assert metrics.token_f1("cat [E1, E2]", "cat") == 1.0


def test_token_f1_empty_cases():
    assert metrics.token_f1("", "") == 1.0
    assert metrics.token_f1("cat", "") == 0.0
    assert metrics.token_f1("", "cat") == 0.0


def test_token_f1_no_overlap():
    assert metrics.token_f1("dog", "cat") == 0.0


def test_token_f1_partial_overlap():
    assert metrics.token_f1("x y y", "y z") == pytest.approx(0.4)


def test_token_f1_uses_multiset_overlap():
    assert metrics.token_f1("y y", "y") == pytest.approx(2 / 3)


# --- latency_percentiles -----------------------------------------------------


def test_latency_percentiles_linear():
    p50, p95 = metrics.latency_percentiles([5, 1, 3, 2, 4])
    assert p50 == pytest.approx(3.0)
    assert p95 == pytest.approx(4.8)


def test_latency_percentiles_single_value():
    assert metrics.latency_percentiles([7.0]) == (7.0, 7.0)


def test_latency_percentiles_empty_is_nan():
    p50, p95 = metrics.latency_percentiles([])
    assert math.isnan(p50)
    assert math.isnan(p95)


# --- paired_bootstrap --------------------------------------------------------

A = [True, True, False, True, False, True, True, False, True, True]
B = [True, False, False, False, False, True, False, False, True, False]


def reference_bootstrap(a, b, resamples, seed):
    a_arr = np.asarray(a, dtype=float)
    b_arr = np.asarray(b, dtype=float)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(a_arr), size=(resamples, len(a_arr)))
    diffs = a_arr[idx].mean(axis=1) - b_arr[idx].mean(axis=1)
    low, high = np.percentile(diffs, [2.5, 97.5])
    return float(low), float(high)


def test_bootstrap_constants():
    assert metrics.BOOTSTRAP_RESAMPLES == 10_000
    assert metrics.BOOTSTRAP_SEED == 20261125


def test_bootstrap_matches_the_specified_procedure():
    result = metrics.paired_bootstrap(A, B, resamples=500, seed=7)
    low, high = reference_bootstrap(A, B, 500, 7)
    assert result.diff == pytest.approx(0.7 - 0.3)
    assert result.low == pytest.approx(low)
    assert result.high == pytest.approx(high)
    assert result.n == len(A)


def test_bootstrap_defaults_use_named_constants():
    default = metrics.paired_bootstrap(A, B)
    explicit = metrics.paired_bootstrap(
        A, B, resamples=metrics.BOOTSTRAP_RESAMPLES, seed=metrics.BOOTSTRAP_SEED
    )
    assert default == explicit


def test_bootstrap_is_seeded_and_repeatable():
    first = metrics.paired_bootstrap(A, B, resamples=300, seed=1)
    again = metrics.paired_bootstrap(A, B, resamples=300, seed=1)
    other = metrics.paired_bootstrap(A, B, resamples=300, seed=2)
    assert first == again
    assert (first.low, first.high) != (other.low, other.high)


def test_bootstrap_degenerate_samples_have_zero_width_interval():
    same = metrics.paired_bootstrap([True, False, True], [True, False, True], resamples=50)
    assert (same.diff, same.low, same.high) == (0.0, 0.0, 0.0)
    all_a = metrics.paired_bootstrap([True] * 4, [False] * 4, resamples=50)
    assert (all_a.diff, all_a.low, all_a.high) == (1.0, 1.0, 1.0)


def test_bootstrap_unpaired_lengths_raise():
    with pytest.raises(ValueError) as error:
        metrics.paired_bootstrap([True, False], [True])
    assert str(error.value) == metrics.UNPAIRED


def test_bootstrap_empty_is_nan_with_n_zero():
    result = metrics.paired_bootstrap([], [])
    assert result.n == 0
    assert math.isnan(result.diff)
    assert math.isnan(result.low)
    assert math.isnan(result.high)


def test_bootstrap_result_is_frozen():
    result = metrics.Bootstrap(0.1, 0.0, 0.2, 5)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.diff = 1.0  # type: ignore[misc]


# --- Number.unit -------------------------------------------------------------


def units(text):
    return [n.unit for n in metrics.parse_numbers(text)]


def test_number_unit_defaults_to_plain():
    assert metrics.Number(1.0, False).unit == "plain"
    assert (metrics.UNIT_PERCENT, metrics.UNIT_MONEY, metrics.UNIT_PLAIN) == (
        "percent",
        "money",
        "plain",
    )


def test_unit_percent_money_and_plain():
    """Fails if every number is typed plain, or a percent is typed money."""
    assert units("up 18%") == ["percent"]
    assert units("$5") == ["money"]
    assert units("590 thousand") == ["money"]
    assert units("12 branches") == ["plain"]


def test_unit_of_a_bare_year_is_plain():
    assert units("in 2023") == ["plain"]


# --- hedged ------------------------------------------------------------------

HEDGE = (
    "One source states the amount was $230,203 [1]. Another source reports $333,073 million [2]."
)


def test_hedged_gold_beside_a_conflicting_figure_with_cue_words():
    """Fails if the second figure is not seen as conflicting."""
    assert metrics.hedged(HEDGE, 230203.0) is True


def test_hedged_needs_the_cue_words():
    """Fails if two figures alone count as a hedge."""
    plain = "The amount was $230,203 [1]. It also reports $333,073 million [2]."
    assert metrics.hedged(plain, 230203.0) is False


def test_hedged_other_figure_equal_to_an_others_gold_is_not_a_conflict():
    """Fails if the `others` golds are ignored."""
    assert metrics.hedged(HEDGE, 230203.0, others=(333073e6,)) is False


def test_hedged_percent_beside_a_money_figure_is_not_a_conflict():
    """Fails if units are not compared."""
    text = "One source states $230,203. Another source reports 12%."
    assert metrics.hedged(text, 230203.0) is False


def test_hedged_without_the_gold_figure_is_false():
    """Fails if a hedge is reported when the gold is absent."""
    text = "One source states $1,000. Another source reports $2,000."
    assert metrics.hedged(text, 230203.0) is False


# --- wilson ------------------------------------------------------------------


def test_wilson_all_hits_has_high_one_and_known_low():
    """Fails if the interval is clipped wrongly or uses the normal approximation."""
    low, high = metrics.wilson(15, 15)
    assert high == pytest.approx(1.0, abs=1e-9)
    assert low == pytest.approx(0.796, abs=1e-3)


def test_wilson_no_trials_is_nan():
    low, high = metrics.wilson(0, 0)
    assert math.isnan(low)
    assert math.isnan(high)


def test_wilson_zero_hits_has_low_zero():
    low, high = metrics.wilson(0, 15)
    assert low == pytest.approx(0.0, abs=1e-9)
    assert high == pytest.approx(0.204, abs=1e-3)


# --- mcnemar_exact -----------------------------------------------------------


def test_mcnemar_exact_is_the_two_sided_exact_binomial():
    """Fails if a chi-square approximation or a one-sided p is used."""
    expected = 2 * sum(math.comb(23, i) for i in range(8)) / 2**23
    assert metrics.mcnemar_exact(16, 7) == expected
    assert metrics.mcnemar_exact(16, 7) == 0.0931396484375
    assert metrics.mcnemar_exact(7, 16) == expected


def test_mcnemar_exact_without_discordant_pairs_is_one():
    assert metrics.mcnemar_exact(0, 0) == 1.0


def test_mcnemar_exact_is_capped_at_one():
    """Fails if a balanced split doubles to above 1."""
    assert metrics.mcnemar_exact(5, 5) == 1.0


# --- quantities --------------------------------------------------------------


def quantity_values(text, **kw):
    return [n.value for n in metrics.quantities(text, **kw)]


@pytest.mark.parametrize(
    "text",
    ["paid on 2023-10-18", "INV-000447", "see S-1", "the IQ8 plan", "the 10-K filing"],
)
def test_quantities_leave_out_numbers_inside_an_identifier(text):
    """Fails if a date part, invoice number, form name or letter-glued number counts."""
    assert quantity_values(text) == []


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("down -5 points", [5.0]),
        ("revenue $1,289,636", [1289636.0]),
        ("margin 25%", [25.0]),
        ("18 percent", [18.0]),
    ],
)
def test_quantities_keep_real_quantities(text, want):
    """Fails if a signed number, money, percent or a number before a word is dropped."""
    assert quantity_values(text) == want


def test_quantity_match_ignores_a_number_inside_a_date():
    """Fails if the 18 of a date matches a gold of 18."""
    assert metrics.quantity_match("paid on 2023-10-18", 18) is False
    assert metrics.numeric_match("paid on 2023-10-18", 18) is True
    assert metrics.quantity_match("paid 18 days late on 2023-10-18", 18) is True


def test_hedged_ignores_numbers_inside_a_date():
    """Fails if a date part is read as the conflicting figure."""
    text = "One source says 40 on 2023-10-18, another source says 40."
    assert metrics.hedged(text, 40.0) is False
