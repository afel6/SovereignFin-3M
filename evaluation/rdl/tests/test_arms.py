"""Tests for the extra model arms, their intervals and their report sections."""

import dataclasses

import numpy as np
import pytest

import verify
from evaluation.rdl import ablation, arms, intervals, raw_graph, report, run
from rdl_engine import metrics
from rdl_engine.data import T1_TYPES
from rdl_engine.features import FEATURE_COLUMNS
from rdl_engine.rules import rule_score
from rdl_engine.train import TrainConfig, fit_b1, fit_b2

ARM_LABELS = (
    "B0f fair rules",
    "B0w weighted rules",
    "B1b GBDT rule-blind",
    "B2b GNN rule-blind",
    "B1r GBDT raw fields",
    "B2r GNN raw fields",
    "B2p GNN raw + pair history",
    "B2v GNN raw + vendor links",
)
COLUMN_PREFIXES = {
    "B0 rules": "b0_rules",
    "B1 GBDT": "b1_gbdt_seed",
    "B2 GNN": "b2_gnn_seed",
    "B0f fair rules": "rules_fair",
    "B0w weighted rules": "rules_weighted",
    "B1b GBDT rule-blind": "gbdt_blind_seed",
    "B2b GNN rule-blind": "gnn_blind_seed",
    "B1r GBDT raw fields": "gbdt_raw_seed",
    "B2r GNN raw fields": "gnn_raw_seed",
    "B2p GNN raw + pair history": "gnn_raw_pair_seed",
    "B2v GNN raw + vendor links": "gnn_raw_vendor_seed",
}
SPEC_COMPARISONS = (
    ("B0w weighted rules", "B1 GBDT"),
    ("B1b GBDT rule-blind", "B2b GNN rule-blind"),
    ("B1r GBDT raw fields", "B2r GNN raw fields"),
    ("B1r GBDT raw fields", "B2p GNN raw + pair history"),
    ("B2r GNN raw fields", "B2p GNN raw + pair history"),
    ("B2r GNN raw fields", "B2v GNN raw + vendor links"),
)
DIRECT_FEATURES = {
    "pair_median_ratio", "days_since_same_amount", "same_amount_prev_count", "pair_within_3d",
    "near_threshold_within_3d", "vendor_age_days", "company_p99_ratio", "paid_is_weekend",
}  # fmt: skip
NONE_FEATURES = {"invoice_weekday", "payment_method", "vendor_category", "size_tier"}
SECTIONS = (
    "## Features and the injection rules",
    "## Rules baselines",
    "## Test AUPRC with 95% intervals",
    "## Comparisons",
    "## What the arms show",
)
GARBAGE = 12345.0
INTERVAL_SAMPLES = 20


def ap(rows, model):
    """Mean test AUPRC of a model's rows columns, picked by the spec's column prefix."""
    labels = np.array(rows.labels)
    columns = [c for c in rows.scores if c.startswith(COLUMN_PREFIXES[model])]
    assert columns, model
    aps = [metrics.average_precision(labels, np.array(rows.scores[c])) for c in columns]
    return float(np.mean(aps))


def section(text, heading):
    start = text.index(heading)
    end = text.find("\n## ", start + 1)
    return text[start : end if end > 0 else len(text)]


def table_cells(text):
    return [
        [c.strip() for c in ln.strip().strip("|").split("|")]
        for ln in text.splitlines()
        if ln.startswith("|") and not set(ln) <= set("|-: ")
    ]


# ---- the old models are unchanged


def test_old_models_equal_a_direct_fit_of_the_old_fitters(results, splits, small_config):
    """Fails if adding the arms changes the B0, B1, B2 means or the B2-B1 paired bootstrap."""
    train, val, test = splits["train"], splits["val"], splits["test"]
    b0 = metrics.average_precision(test.y, rule_score(test.features)[test.target_pos])
    b1 = [fit_b1(train, val, s).predict(test)[test.target_pos] for s in small_config.seeds]
    b2 = [
        fit_b2(train, val, TrainConfig(gnn=small_config.gnn, seed=s)).predict(test)[test.target_pos]
        for s in small_config.seeds
    ]
    got = results.metrics
    assert got["B0 rules"]["test_auprc"][0] == pytest.approx(b0, abs=1e-12)
    assert got["B1 GBDT"]["test_auprc"][0] == pytest.approx(metrics.mean_ap(test.y, b1), abs=1e-12)
    assert got["B2 GNN"]["test_auprc"][0] == pytest.approx(metrics.mean_ap(test.y, b2), abs=1e-12)
    boot = metrics.paired_bootstrap(test.y, b1, b2, small_config.bootstrap_samples)
    assert (results.bootstrap_diff, results.bootstrap_low, results.bootstrap_high) == (
        boot.diff, boot.low, boot.high,
    )  # fmt: skip


# ---- arms, order, columns, headline claims


def test_arms_are_the_eight_labels_in_order(results):
    """Fails if an arm is missing, renamed or out of order."""
    assert tuple(results.arms) == ARM_LABELS
    assert tuple(arm.label for arm in arms.ARMS) == ARM_LABELS


def test_arm_columns_stay_out_of_the_headline_claims(results):
    """Fails if an arm column starts with a claim prefix, so verify's three claims shift."""
    rows = results.test_rows
    for name, prefix in verify.RDL_MODELS:
        matched = [c for c in rows.scores if c.startswith(prefix)]
        expected = ["b0_rules"] if prefix == "b0_rules" else [f"{prefix}0", f"{prefix}1"]
        assert matched == expected, name
    for model in ("B0 rules", "B1 GBDT", "B2 GNN"):
        reported = results.metrics[model]["test_auprc"][0]
        assert ap(rows, model) == pytest.approx(reported, abs=1e-12)


@pytest.mark.parametrize("model", ARM_LABELS)
def test_arm_column_means_equal_the_reported_test_auprc(results, model):
    """Fails if an arm's rows columns are not the scores its reported AUPRC came from."""
    expected = results.metrics[model]["test_auprc"][0]
    assert ap(results.test_rows, model) == pytest.approx(expected, abs=1e-12)


def stub_arm(seen, seeded, raw_gnn):
    def fit(train, val, config):
        seen.append((config.seed, config.gnn))
        return arms.FittedModel("stub", 0.0, lambda s: np.zeros(len(s.snapshot.transactions)))

    return arms.Arm("stub", "stub", fit, seeded=seeded, raw_gnn=raw_gnn)


@pytest.mark.parametrize(
    ("seeded", "raw_gnn", "want_seeds", "want_hidden"),
    [(True, True, [0, 1], 5), (True, False, [0, 1], 9), (False, False, [0], 9)],
)
def test_arm_runs_once_per_seed_or_once_and_uses_its_gnn_config(
    splits, small_config, seeded, raw_gnn, want_seeds, want_hidden
):
    """Fails if a raw arm gets the full GNN config, or an unseeded arm runs once per seed."""
    config = dataclasses.replace(
        small_config,
        gnn=dataclasses.replace(small_config.gnn, hidden=9),
        raw_gnn=dataclasses.replace(small_config.raw_gnn, hidden=5),
    )
    seen = []
    out = run._run_arm(splits, config, stub_arm(seen, seeded, raw_gnn))
    assert len(out) == len(want_seeds)
    assert [s for s, _ in seen] == want_seeds
    assert {g.hidden for _, g in seen} == {want_hidden}


# ---- what the arms cannot see


def perturbed(split, columns):
    """The split with the given feature columns replaced by a large constant."""
    features = split.features.assign(**{c: GARBAGE for c in columns})
    return dataclasses.replace(split, features=features)


@pytest.mark.parametrize("fit", [arms.fit_blind_gbdt, arms.fit_blind_gnn])
def test_rule_blind_scores_ignore_the_dropped_columns(splits, small_config, fit):
    """Fails if a rule-blind arm reads the unblinded split when it scores."""
    train, val, test = splits["train"], splits["val"], splits["test"]
    model = fit(train, val, TrainConfig(gnn=small_config.gnn, seed=0))
    base = model.predict(test)
    shifted = model.predict(perturbed(test, ablation.DROPPED_COLUMNS))
    assert shifted.shape == base.shape
    np.testing.assert_array_equal(shifted, base)


@pytest.mark.parametrize(
    "fit",
    [arms.fit_raw_gbdt, lambda t, v, c: arms.fit_raw_gnn(raw_graph.PAIR, t, v, c)],
    ids=["gbdt_raw", "gnn_raw_pair"],
)
def test_raw_arms_do_not_depend_on_the_engineered_features(splits, small_config, fit):
    """Fails if a raw arm reads FEATURE_COLUMNS, whether when fitting or when scoring."""
    config = TrainConfig(gnn=small_config.raw_gnn, seed=0)
    real = fit(splits["train"], splits["val"], config)
    garbled = {n: perturbed(s, FEATURE_COLUMNS) for n, s in splits.items()}
    other = fit(garbled["train"], garbled["val"], config)
    np.testing.assert_array_equal(other.predict(garbled["test"]), real.predict(splits["test"]))
    assert other.val_ap == real.val_ap


# ---- intervals and comparisons


def oracle_and_flat(test):
    """Scores of the test targets: a perfect model, an identical twin and a constant one."""
    best = np.asarray(test.y, dtype=float)
    return {"best": [best], "flat": [np.zeros_like(best)], "twin": [best.copy()]}


def compute(test, scores, pairs=(("flat", "best"),)):
    return intervals.compute_intervals(test, scores, pairs, INTERVAL_SAMPLES)


def test_type_target_leaves_other_types_out_of_the_negatives(target_split):
    """Fails if a type target keeps the other types' positives as negatives."""
    scores = oracle_and_flat(target_split)
    out = compute(target_split, scores)
    for kind in T1_TYPES:
        interval = out.by_model["best"][kind]
        assert interval.point == pytest.approx(1.0)
        assert interval.low <= interval.point <= interval.high
    column = target_split.types["amount_spike"].to_numpy()
    rows = (column == 1) | (target_split.y == 0)
    flat = scores["flat"][0]
    want = metrics.average_precision(column[rows], flat[rows])
    assert out.by_model["flat"]["amount_spike"].point == pytest.approx(want)


def test_point_is_the_mean_over_seeds_and_models_share_resamples(target_split):
    """Fails if the point is not the mean test AUPRC over seeds, or models see other resamples."""
    scores = oracle_and_flat(target_split)
    scores["mixed"] = scores["best"] + scores["flat"]
    out = compute(target_split, scores)
    flat = metrics.average_precision(target_split.y, np.zeros(len(target_split.y)))
    assert out.by_model["mixed"]["all"].point == pytest.approx((1.0 + flat) / 2)
    assert out.by_model["twin"]["all"] == out.by_model["best"]["all"]
    assert out.samples == INTERVAL_SAMPLES


def test_target_without_positives_gives_none(target_split):
    """Fails if a type with no positive raises or gets an interval."""
    empty = dataclasses.replace(target_split, types=target_split.types.assign(split_payment=0))
    out = compute(empty, oracle_and_flat(empty))
    assert out.by_model["best"]["split_payment"] is None
    assert out.by_model["best"]["amount_spike"] is not None


def test_comparison_is_other_minus_base(target_split):
    """Fails if the difference is base minus other, or its verdict is not metrics.verdict."""
    scores = oracle_and_flat(target_split)
    (up,) = compute(target_split, scores, (("flat", "best"),)).comparisons
    (down,) = compute(target_split, scores, (("best", "flat"),)).comparisons
    flat = metrics.average_precision(target_split.y, np.zeros(len(target_split.y)))
    assert (up.base, up.other) == ("flat", "best")
    assert up.diff == pytest.approx(1.0 - flat)
    assert down.diff == pytest.approx(flat - 1.0)
    assert (up.verdict, down.verdict) == ("above zero", "below zero")
    assert up.low <= up.high


def test_seeds_agree_only_when_every_seed_pair_has_the_same_sign(target_split):
    """Fails if one seed that ties or beats the other model still counts as agreement."""
    scores = oracle_and_flat(target_split)
    scores["mixed"] = scores["best"] + scores["flat"]
    up, down, split = compute(
        target_split, scores, (("flat", "best"), ("best", "flat"), ("mixed", "best"))
    ).comparisons
    assert (up.seeds_agree, down.seeds_agree) == (True, True)
    assert split.seeds_agree is False
    assert split.diff > 0


def test_results_comparisons_are_the_listed_pairs_with_other_minus_base(results):
    """Fails if a pair is missing or reordered, or a difference is not the mean AP gap."""
    found = tuple((c.base, c.other) for c in results.intervals.comparisons)
    assert found == SPEC_COMPARISONS
    for c in results.intervals.comparisons:
        want = ap(results.test_rows, c.other) - ap(results.test_rows, c.base)
        assert c.diff == pytest.approx(want, abs=1e-12)
        assert c.verdict == metrics.verdict(metrics.Bootstrap(c.diff, c.low, c.high))


def test_results_intervals_cover_every_model_and_target(results):
    """Fails if a model or target is missing, or the all-target point is not the reported AUPRC."""
    assert set(results.intervals.by_model) == set(COLUMN_PREFIXES)
    for model, by_target in results.intervals.by_model.items():
        assert set(by_target) == {"all", *T1_TYPES}
        point = results.metrics[model]["test_auprc"][0]
        assert by_target["all"].point == pytest.approx(point, abs=1e-12)


# ---- report


def test_main_table_keeps_the_three_rows_then_the_arm_rows(results):
    """Fails if the three old rows move, lose the mean ± sd form, or an arm row is missing."""
    rows = table_cells(section(report.render(results), "## Main results"))[1:]
    assert [r[0] for r in rows] == ["B0 rules", "B1 GBDT", "B2 GNN", *ARM_LABELS]
    for r in rows:
        mean, sd = r[2].split("±")
        assert float(mean) == pytest.approx(results.metrics[r[0]]["test_auprc"][0], abs=5e-4)
        assert float(sd) >= 0.0


def test_render_has_the_new_sections_in_order(results):
    """Fails if one of the five new sections is missing or out of order."""
    text = report.render(results)
    positions = [text.index(h + "\n") for h in SECTIONS]
    assert positions == sorted(positions)


def test_features_section_lists_every_feature_with_relation_and_status(results):
    """Fails if a feature row is missing, or a direct feature is shown as kept."""
    rows = table_cells(section(report.render(results), SECTIONS[0]))[1:]
    assert [r[0].strip("`") for r in rows] == list(FEATURE_COLUMNS)
    for r in rows:
        name = r[0].strip("`")
        relation = (
            "direct" if name in DIRECT_FEATURES else "none" if name in NONE_FEATURES else "partial"
        )
        assert r[2] == relation
        assert r[3] == ("dropped" if relation == "direct" else "kept")


def test_rules_section_states_the_window_and_both_precision_recall_pairs(results):
    """Fails if the chosen window, its train precision/recall or the 1-30 day pair is missing."""
    w = results.duplicate_window
    text = section(report.render(results), SECTIONS[1])
    assert f"1-{w.max_days} days" in text
    for value in (w.precision, w.recall, w.wide_precision, w.wide_recall):
        assert f"{value:.3f}" in text
    assert "1-30 days" in text


def test_interval_table_has_a_row_per_model_and_a_column_per_target(results):
    """Fails if a model row or a target column is missing, or the base rates are not stated."""
    text = section(report.render(results), SECTIONS[2])
    rows = table_cells(text)
    assert rows[0] == ["Model", "all", *T1_TYPES]
    assert [r[0] for r in rows[1:]] == list(COLUMN_PREFIXES)
    assert all(len(r) == 2 + len(T1_TYPES) for r in rows)
    test = results.counts["test"]
    assert f"all {test['positives'] / test['targets']:.3f}" in text


def test_comparisons_section_has_a_row_per_pair(results):
    """Fails if a comparison row is missing."""
    rows = table_cells(section(report.render(results), SECTIONS[3]))[1:]
    assert [r[0] for r in rows] == [f"{o} minus {b}" for b, o in SPEC_COMPARISONS]
    agree = ["yes" if c.seeds_agree else "no" for c in results.intervals.comparisons]
    assert [r[-1] for r in rows] == agree


def test_leak_check_says_it_does_not_cover_rule_restating_features(results):
    """Fails if the leak-check section claims more than the id and invoice-number format."""
    text = section(report.render(results), "## Leak check")
    assert "does not cover features that restate an injection rule" in text
