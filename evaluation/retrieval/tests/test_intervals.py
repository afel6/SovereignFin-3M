"""Bootstrap intervals, paired differences and the intervals report."""

import numpy as np
import pytest

from evaluation.core.metrics import BOOTSTRAP_RESAMPLES
from evaluation.retrieval.intervals import (
    MODE_LABELS,
    PAIRS,
    Summary,
    bootstrap,
    main,
    render,
    summarize,
    summarize_pair,
)
from evaluation.retrieval.rows import RankRow, write_rows

HEADER = "| Ranker | Setting | Queries | Recall@1 | Recall@5 | Recall@10 | MRR@10 |"
SEPARATOR = "|---|---|---|---|---|---|---|"
UNREADABLE_PREFIX = "A rows file cannot be read"


def row(row_id, mode, relevant, ranks, split="test"):
    return RankRow(row_id, mode, relevant, tuple(ranks), split)


# ---- bootstrap -------------------------------------------------------------


def random_values(n=40, m=2, seed=1):
    return np.random.default_rng(seed).integers(0, 2, size=(n, m)).astype(float)


def test_bootstrap_is_deterministic_for_a_seed_and_differs_between_seeds():
    """Catches an unseeded generator, or a seed argument that is ignored."""
    values = random_values()
    first = bootstrap(values, resamples=300, seed=7)
    again = bootstrap(values, resamples=300, seed=7)
    other = bootstrap(values, resamples=300, seed=8)
    assert all(np.array_equal(a, b) for a, b in zip(first, again, strict=True))
    assert not all(np.array_equal(a, b) for a, b in zip(first, other, strict=True))


def test_bootstrap_interval_brackets_the_mean_with_one_bound_per_column():
    """Catches pooled percentiles over all columns, or swapped low and high."""
    values = random_values(n=60, m=3)
    lows, highs = bootstrap(values, resamples=1000)
    assert lows.shape == highs.shape == (3,)
    means = values.mean(axis=0)
    assert np.all(lows <= means)
    assert np.all(means <= highs)
    assert np.all(lows < highs)


def test_bootstrap_of_a_constant_column_has_zero_width_next_to_a_varying_one():
    """Catches percentiles pooled across columns, or noise added to a constant."""
    values = np.column_stack([np.full(30, 0.5), np.array([0.0, 1.0] * 15)])
    lows, highs = bootstrap(values, resamples=500)
    assert (lows[0], highs[0]) == (0.5, 0.5)
    assert lows[1] < 0.5 < highs[1]


def test_bootstrap_three_queries_tells_2_5_and_97_5_from_5_and_95():
    """Catches percentiles other than 2.5 and 97.5: for one 1 and two 0s the resampled means are
    0, 1/3, 2/3, 1 with cumulative shares .296, .741, .963, 1, so the 97.5th percentile is 1
    while the 95th is 2/3; the mirrored column does the same for the low bound."""
    values = np.array([[1.0, 0.0], [0.0, 1.0], [0.0, 1.0]])
    lows, highs = bootstrap(values)
    assert highs[0] == pytest.approx(1.0)
    assert lows[1] == pytest.approx(0.0)
    assert lows[0] == pytest.approx(0.0)
    assert highs[1] == pytest.approx(1.0)


class RecordingGenerator:
    def __init__(self, inner, sizes):
        self.inner = inner
        self.sizes = sizes

    def integers(self, *args, **kwargs):
        draw = self.inner.integers(*args, **kwargs)
        self.sizes.append(draw.shape)
        return draw


def record_draws(monkeypatch):
    sizes = []
    real = np.random.default_rng
    monkeypatch.setattr(
        np.random, "default_rng", lambda seed: RecordingGenerator(real(seed), sizes)
    )
    return sizes


def test_bootstrap_never_draws_all_resamples_at_once(monkeypatch):
    """Catches one (resamples, n) index array: every draw is at most `chunk` rows."""
    values = random_values(n=5)
    sizes = record_draws(monkeypatch)
    bootstrap(values, resamples=1200, chunk=500)
    assert sizes == [(500, 5), (500, 5), (200, 5)]


def test_bootstrap_default_draws_10000_resamples_in_chunks_of_500(monkeypatch):
    """Catches a wrong default resample count or chunk size."""
    values = random_values(n=4)
    sizes = record_draws(monkeypatch)
    bootstrap(values)
    assert sum(s[0] for s in sizes) == BOOTSTRAP_RESAMPLES == 10_000
    assert max(s[0] for s in sizes) == 500
    assert {s[1] for s in sizes} == {4}


# ---- summaries -------------------------------------------------------------


def test_summarize_means_are_the_row_metrics_means_and_intervals_bracket_them():
    """Catches wrong metric order, a wrong query count or intervals not around the mean."""
    rows = [row("a", "on", 2, (1, 7)), row("b", "on", 1, ()), row("c", "on", 4, (4, 12))]
    s = summarize("on", rows)
    assert (s.name, s.queries) == ("on", 3)
    assert s.means == pytest.approx((0.5 / 3, 0.75 / 3, 1.25 / 3, 1.25 / 3))
    assert all(lo <= m <= hi for lo, m, hi in zip(s.lows, s.means, s.highs, strict=True))
    assert len(s.means) == len(s.lows) == len(s.highs) == 4


def test_summary_is_frozen():
    """Catches a mutable summary."""
    s = Summary("a", 1, (0.0,) * 4, (0.0,) * 4, (0.0,) * 4)
    with pytest.raises(AttributeError):
        s.queries = 2


def test_summarize_pair_is_a_minus_b_joined_on_row_id_not_position():
    """Catches b - a, and pairing rows by their position in the lists."""
    a = [row("x", "on", 1, (1,)), row("y", "on", 1, ())]
    b = [row("y", "off", 1, (3,)), row("x", "off", 1, (2,))]
    s = summarize_pair(a, b, "on - off")
    assert s.name == "on - off"
    assert s.queries == 2
    assert s.means == pytest.approx((0.5, -0.5, -0.5, 1 / 12))


@pytest.mark.parametrize(
    "b_ids",
    [["x"], ["x", "y", "z"], ["x", "z"]],
)
def test_summarize_pair_refuses_different_row_id_sets(b_ids):
    """Catches silently dropping unmatched rows, or comparing equal-length lists by position."""
    a = [row("x", "on", 1, (1,)), row("y", "on", 1, (1,))]
    b = [row(i, "off", 1, (1,)) for i in b_ids]
    with pytest.raises(ValueError):
        summarize_pair(a, b, "on - off")


# ---- render ----------------------------------------------------------------


def test_render_cells_use_three_decimals_with_interval_and_labels():
    """Catches wrong precision, missing brackets, wrong columns or labels."""
    s = Summary("on", 3, (0.5, 0.12345, 1.0, 0.0), (0.25, 0.1, 1.0, 0.0), (0.75, 0.5, 1.0, 0.0))
    lines = render([s], {"on": ("hybrid (RRF)", "a setting")})
    assert lines == [
        HEADER,
        SEPARATOR,
        "| hybrid (RRF) | a setting | 3 | 0.500 [0.250, 0.750] | 0.123 [0.100, 0.500] "
        "| 1.000 [1.000, 1.000] | 0.000 [0.000, 0.000] |",
    ]


def test_render_signed_cells_show_plus_and_minus_and_a_plus_on_zero():
    """Catches unsigned cells in the paired table."""
    s = Summary("d", 2, (0.25, -0.5, 0.0, 0.5), (-0.25, -0.75, -0.125, 0.0), (0.5, -0.25, 0.125, 1))
    cells = render([s], {}, signed=True)[2]
    assert cells == (
        "| d | - | 2 | +0.250 [-0.250, +0.500] | -0.500 [-0.750, -0.250] "
        "| +0.000 [-0.125, +0.125] | +0.500 [+0.000, +1.000] |"
    )


def test_render_unknown_name_is_its_own_ranker_with_a_dash_setting():
    """Catches a KeyError for an unlabelled name."""
    s = Summary("zzz", 1, (0.0,) * 4, (0.0,) * 4, (0.0,) * 4)
    assert render([s], {})[2].startswith("| zzz | - | 1 |")


def test_mode_labels_name_the_ranker_and_setting_of_every_mode():
    """Catches a wrong ranker label, or a setting text other than the one the report shows."""
    assert len(MODE_LABELS) == 9
    assert MODE_LABELS["oracle"] == (
        "hybrid (RRF)",
        "dataset ticker filter, every query (upper bound)",
    )
    assert MODE_LABELS["on"] == ("hybrid (RRF)", "ticker filter on (questions naming the company)")
    assert MODE_LABELS["off"] == ("hybrid (RRF)", "ticker filter off (the same questions)")
    assert MODE_LABELS["dense_on"] == ("dense", MODE_LABELS["on"][1])
    assert MODE_LABELS["bm25_off"] == ("BM25", MODE_LABELS["off"][1])
    assert MODE_LABELS["bm25_oracle"] == ("BM25", MODE_LABELS["oracle"][1])


def test_pairs_are_every_ranker_pair_per_setting_in_order():
    """Catches a missing, extra, reordered or reversed pair."""
    assert PAIRS == (
        ("on", "off"),
        ("oracle", "dense_oracle"),
        ("oracle", "bm25_oracle"),
        ("on", "dense_on"),
        ("on", "bm25_on"),
        ("off", "dense_off"),
        ("off", "bm25_off"),
        ("dense_oracle", "bm25_oracle"),
        ("dense_on", "bm25_on"),
        ("dense_off", "bm25_off"),
    )


# ---- command line ----------------------------------------------------------


def rows_file(tmp_path, name, rows, split="test"):
    path = tmp_path / name
    write_rows(path, split, rows)
    return path


def both_files(tmp_path):
    """on/off over r1, r2 in one file and dense_on over the same queries in another."""
    first = [
        row("r1", "on", 1, (1,)),
        row("r2", "on", 1, (2,)),
        row("r1", "off", 1, (3,)),
        row("r2", "off", 1, ()),
    ]
    second = [row("r1", "dense_on", 1, (1,)), row("r2", "dense_on", 1, (5,))]
    return rows_file(tmp_path, "a.csv", first), rows_file(tmp_path, "b.csv", second)


def run(tmp_path, *paths, extra=()):
    out = tmp_path / "report.md"
    code = main(["--rows", *map(str, paths), "--out", str(out), *extra])
    return code, out


def paired_section(text):
    return text.split("## Paired differences", 1)[1]


def test_report_shows_a_pair_only_when_both_modes_are_loaded(tmp_path, capsys):
    """Catches pairs of absent modes, a missing pair, or per-mode rows for absent modes."""
    a, b = both_files(tmp_path)
    code, out = run(tmp_path, a, b)
    assert code == 0
    text = out.read_text(encoding="utf-8")
    pairs = [line for line in paired_section(text).splitlines() if line.startswith("| ")][1:]
    assert [line.split(" | ")[:2] for line in pairs] == [
        ["| hybrid (RRF)", "filter on - filter off"],
        ["| hybrid (RRF) - dense", "ticker filter on (questions naming the company)"],
    ]
    per_mode = text.split("## Per mode", 1)[1].split("## Paired differences")[0]
    per_mode_rows = [line for line in per_mode.splitlines() if line.startswith("| ")][1:]
    assert len(per_mode_rows) == 3
    assert not any("| BM25" in line for line in text.splitlines())


def test_report_paired_cells_are_signed_differences_a_minus_b(tmp_path):
    """Catches b - a and unsigned paired cells (on rank 1,2 vs off rank 3,none)."""
    a, _ = both_files(tmp_path)
    _, out = run(tmp_path, a)
    pair = [
        line
        for line in paired_section(out.read_text(encoding="utf-8")).splitlines()
        if line.startswith("| hybrid (RRF) | filter on")
    ][0]
    # Recall@1: on (1+0)/2 minus off (0+0)/2 = +0.500; MRR@10: (1+1/2)/2 - (1/3+0)/2 = +0.583.
    assert "| 2 | +0.500 [" in pair
    assert pair.split(" | ")[-1].startswith("+0.583 [")


def test_report_text_has_title_method_rankers_sources_and_is_ascii(tmp_path):
    """Catches a wrong title, missing method facts, missing sources, or non-ASCII characters."""
    a, b = both_files(tmp_path)
    _, out = run(tmp_path, a, b)
    text = out.read_text(encoding="utf-8")
    text.encode("ascii")
    assert text.splitlines()[0] == "# Retrieval intervals and ablation: test split"
    for fact in ("10000 resamples", "20261125", "95%", "2.5th", "97.5th", "0.65", "RRF"):
        assert fact in text
    sources = next(line for line in text.splitlines() if line.startswith("Sources: "))
    assert a.as_posix() in sources
    assert b.as_posix() in sources
    assert sources.index(a.as_posix()) < sources.index(b.as_posix())
    assert "## Per mode" in text
    assert text.index("## Per mode") < text.index("## Paired differences")
    assert "\r" not in text


def test_report_is_identical_between_runs_and_split_title_follows_the_option(tmp_path):
    """Catches a clock- or run-dependent bootstrap, and a hard-coded split title."""
    rows = [row("r1", "on", 1, (1,), "dev"), row("r2", "on", 1, (4,), "dev")]
    path = rows_file(tmp_path, "d.csv", rows, split="dev")
    _, first = run(tmp_path, path, extra=("--split", "dev"))
    first_text = first.read_text(encoding="utf-8")
    _, second = run(tmp_path, path, extra=("--split", "dev"))
    assert second.read_text(encoding="utf-8") == first_text
    assert first_text.startswith("# Retrieval intervals and ablation: dev split")


def test_default_out_path_is_intervals_split_md_under_evaluation_retrieval(tmp_path, monkeypatch):
    """Catches a wrong default report path, or not creating its folder."""
    a, _ = both_files(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert main(["--rows", str(a)]) == 0
    assert (tmp_path / "evaluation" / "retrieval" / "intervals_test.md").is_file()


def test_row_of_another_split_is_one_line_exit_1_and_nothing_written(tmp_path, capsys):
    """Catches mixing dev rows into a test report."""
    path = rows_file(tmp_path, "dev.csv", [row("r1", "on", 1, (1,), "dev")], split="dev")
    code, out = run(tmp_path, path)
    assert code == 1
    assert len(capsys.readouterr().err.splitlines()) == 1
    assert not out.exists()


def test_duplicate_row_id_and_mode_in_one_file_or_across_files_is_one_line_exit_1(tmp_path, capsys):
    """Catches double-counting a repeated (row_id, mode), within a file or between files."""
    one = rows_file(tmp_path, "one.csv", [row("r1", "on", 1, (1,)), row("r1", "on", 1, (2,))])
    code, out = run(tmp_path, one)
    assert code == 1
    assert len(capsys.readouterr().err.splitlines()) == 1
    assert not out.exists()
    two = rows_file(tmp_path, "two.csv", [row("r1", "on", 1, (1,))])
    code, _ = run(tmp_path, two, two)
    assert code == 1
    assert len(capsys.readouterr().err.splitlines()) == 1


def test_the_same_row_id_in_different_modes_is_not_a_duplicate(tmp_path):
    """Catches a duplicate check on row_id alone."""
    path = rows_file(tmp_path, "m.csv", [row("r1", "on", 1, (1,)), row("r1", "off", 1, (2,))])
    code, _ = run(tmp_path, path)
    assert code == 0


def test_unreadable_rows_file_is_one_line_exit_1(tmp_path, capsys):
    """Catches a traceback for a bad rows file."""
    bad = tmp_path / "bad.csv"
    bad.write_text("not,a,rows,file\n", encoding="utf-8")
    code, out = run(tmp_path, bad)
    assert code == 1
    err = capsys.readouterr().err
    assert err.splitlines() == [err.rstrip("\n")]
    assert err.startswith(UNREADABLE_PREFIX)
    assert not out.exists()


def test_unwritable_out_is_one_line_exit_1(tmp_path, capsys):
    """Catches a traceback when --out is a folder."""
    a, _ = both_files(tmp_path)
    code = main(["--rows", str(a), "--out", str(tmp_path)])
    assert code == 1
    assert len(capsys.readouterr().err.splitlines()) == 1


def test_rows_file_with_a_zero_relevant_count_is_one_line_exit_1(tmp_path, capsys):
    """Catches a ZeroDivisionError traceback for a row with relevant 0."""
    path = tmp_path / "zero.csv"
    path.write_text("row_id,split,mode,relevant,ranks\nr1,test,on,0,\n", encoding="utf-8")
    code, out = run(tmp_path, path)
    assert code == 1
    err = capsys.readouterr().err
    assert len(err.splitlines()) == 1 and err.startswith(UNREADABLE_PREFIX)
    assert not out.exists()
