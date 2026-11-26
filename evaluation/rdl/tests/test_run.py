"""Tests for evaluation/rdl/run.py and report.py on the small hand-built data set."""

import dataclasses
import gzip
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from evaluation.rdl import report, run
from evaluation.rdl import rows as rdl_rows
from rdl_engine import gbdt, gnn
from rdl_engine.data import MISSING_MESSAGE, T1_TYPES, load_labels, load_tables
from rdl_engine.dataset import build_splits
from rdl_engine.gnn import GnnConfig
from rdl_engine.metrics import average_precision
from rdl_engine.tests.fixture_data import DATA_SNAPSHOT, oracle, positive_ids, write_fixture

MODELS = report.MODELS
SEEDS = (0, 1)
BOOTSTRAP = 20
SUBPROCESS_LIMIT_SECONDS = 300  # only catches a hang; a start takes about 35 s
POSITIVES_PER_WINDOW = 7  # spike, duplicate, weekend, new vendor and 3 split rows
SMALL = run.EvalConfig(
    seeds=SEEDS, gnn=GnnConfig(hidden=8, epochs=3, eval_every=1), bootstrap_samples=BOOTSTRAP
)
VERDICTS = {
    "above zero": "The GNN adds value",
    "includes zero": "no evidence the GNN adds value",
    "below zero": "the GNN is worse than the GBDT",
}
HEADINGS = (
    "Setup",
    "Main results",
    "Per-type recall",
    "GNN vs GBDT",
    "Production model",
    "Leak check",
    "Runtime and hardware",
    "Seeds",
)


@pytest.fixture(scope="module")
def fixture(tmp_path_factory):
    return write_fixture(tmp_path_factory.mktemp("rdl_eval"))


@pytest.fixture(scope="module")
def results(fixture):
    return run.evaluate(fixture.data_dir, SMALL)


def test_results_hold_three_models_with_mean_and_sd(results):
    """Fails if a model is missing, a metric lacks its sd, or the rules model varies by seed."""
    assert set(results.metrics) == set(MODELS)
    for model, table in results.metrics.items():
        for mean, sd in table.values():
            assert 0.0 <= mean <= 1.0
            assert sd >= 0.0
            if model == "B0 rules":
                assert sd == 0.0


def test_results_verdict_choice_and_seeds(results):
    """Fails if the verdict is another string, production is not B1 or B2, or seeds are lost."""
    assert results.verdict in VERDICTS
    assert results.production in {"B1 GBDT", "B2 GNN"}
    assert tuple(results.seeds) == SEEDS
    assert results.bootstrap_samples == BOOTSTRAP
    assert results.data_snapshot == DATA_SNAPSHOT
    assert results.bootstrap_low <= results.bootstrap_high


def test_results_counts_and_leak_keys(results):
    """Fails if positives or per-type counts differ from the crafted rows of each window."""
    for split in ("train", "val", "test"):
        assert results.counts[split]["positives"] == POSITIVES_PER_WINDOW
        assert results.counts[split]["amount_spike"] == 1
        assert results.counts[split]["split_payment"] == 3
    assert set(results.leak) == {*T1_TYPES, "union"}


def heading_lines(text):
    return [line for line in text.splitlines() if line.startswith("#")]


def test_render_has_sections_models_and_leak_table(results):
    """Fails if a section, a model row, the plus-minus form or a leak row is missing."""
    text = report.render(results)
    headings = heading_lines(text)
    for name in HEADINGS:
        assert any(name in h for h in headings), name
    for model in MODELS:
        rows = [ln for ln in text.splitlines() if ln.startswith("|") and model in ln]
        assert rows, model
        assert any("±" in ln for ln in rows), model
    leak_text = text[text.index("Leak check") :]
    for kind in (*T1_TYPES, "union"):
        assert kind in leak_text
    assert f"{results.base_rate:.3f}" in text
    assert "\r" not in text


def test_render_per_type_section_explains_the_shared_budget(results):
    """Fails if the per-type section omits the shared-budget note or prints another ceiling."""
    text = report.render(dataclasses.replace(results, ceiling=0.4567))
    start = text.index("## Per-type recall")
    section = text[start : text.index("\n## ", start + 1)]
    assert "All types share one budget per month" in section
    assert "the overall ceiling is 0.457." in section


@pytest.mark.parametrize("verdict", list(VERDICTS))
def test_render_verdict_sentence_matches_the_verdict(results, verdict):
    """Fails if a verdict prints another verdict's sentence, or two sentences."""
    text = report.render(dataclasses.replace(results, verdict=verdict))
    assert VERDICTS[verdict] in text
    for other, sentence in VERDICTS.items():
        if other != verdict:
            assert sentence not in text


def test_main_writes_report_with_lf_and_prints_one_line(
    results, fixture, tmp_path, monkeypatch, capsys
):
    """Fails if the file has CRLF, is not the rendered report, or several lines are printed."""
    monkeypatch.setattr(run, "evaluate", lambda data_dir, config: results)
    out = tmp_path / "r.md"
    code = run.main(["--data-dir", str(fixture.data_dir), "--out", str(out)])
    captured = capsys.readouterr()
    assert code == 0
    assert out.read_bytes() == report.render(results).encode("utf-8")
    assert b"\r" not in out.read_bytes()
    assert len((captured.out + captured.err).splitlines()) == 1


def test_main_missing_data_dir_is_one_line_failure(tmp_path, capsys):
    """Fails if a missing data folder shows a traceback, a path, or exits 0."""
    out = tmp_path / "r.md"
    code = run.main(["--data-dir", str(tmp_path / "absent"), "--out", str(out)])
    text = capsys.readouterr()
    shown = text.out + text.err
    assert code == 1
    assert len(shown.splitlines()) == 1
    assert "Traceback" not in shown
    assert str(tmp_path) not in shown
    assert not out.exists()


def _failure_line(capsys):
    text = capsys.readouterr()
    return text.out + text.err


def test_render_marks_an_unchecked_leak_entry(results):
    """Fails if a None leak entry prints numbers or "no leak" instead of "not checked"."""
    text = report.render(dataclasses.replace(results, leak={**results.leak, "union": None}))
    row = next(ln for ln in text.splitlines() if ln.startswith("| union"))
    assert row == "| union | not checked | not checked | not checked | not checked |"
    assert "no leak" not in row


def test_main_out_that_is_a_folder_is_one_line_failure(
    results, fixture, tmp_path, monkeypatch, capsys
):
    """Fails if an output path that is a folder gives another message or a path."""
    monkeypatch.setattr(run, "evaluate", lambda data_dir, config: results)
    code = run.main(["--data-dir", str(fixture.data_dir), "--out", str(tmp_path)])
    assert code == 1
    assert _failure_line(capsys) == "The output path is a folder.\n"


def test_main_out_in_a_missing_folder_is_one_line_failure(
    results, fixture, tmp_path, monkeypatch, capsys
):
    """Fails if an output folder that does not exist gives another message or a path."""
    monkeypatch.setattr(run, "evaluate", lambda data_dir, config: results)
    out = tmp_path / "absent" / "r.md"
    code = run.main(["--data-dir", str(fixture.data_dir), "--out", str(out)])
    assert code == 1
    assert _failure_line(capsys) == "The output folder does not exist.\n"


def test_main_data_file_that_is_a_folder_is_one_line_failure(tmp_path, capsys):
    """Fails if companies.csv as a folder shows a traceback or a path."""
    data_dir = write_fixture(tmp_path / "data").data_dir
    (data_dir / "companies.csv").unlink()
    (data_dir / "companies.csv").mkdir()
    code = run.main(["--data-dir", str(data_dir), "--out", str(tmp_path / "r.md")])
    assert code == 1
    assert _failure_line(capsys) == "companies.csv is a folder, not a data file.\n"


PRODUCTION_HEAD = "## Production model"


def production_lines(text):
    start = text.index(PRODUCTION_HEAD) + len(PRODUCTION_HEAD)
    section = text[start : text.index("\n## ", start)]
    return [ln for ln in section.splitlines() if ln.strip()]


def test_production_model_is_the_training_seed_choice(fixture, monkeypatch):
    """Fails if the model is named by the mean, the first run or not by choose at seed 0."""
    positives = positive_ids(fixture)
    monkeypatch.setattr(gbdt, "fit_gbdt", lambda features, y, seed: seed)
    monkeypatch.setattr(
        gbdt, "predict_gbdt", lambda model, f: oracle(f.index, positives, flip=(model != 0))
    )
    monkeypatch.setattr(gnn, "fit_gnn", lambda *args, **kwargs: args[-1])

    def predict_gnn(model, graph):
        n = graph["transaction"].x.shape[0]
        return oracle(np.arange(1, n + 1), positives, flip=(model == 0))

    monkeypatch.setattr(gnn, "predict_gnn", predict_gnn)
    config = run.EvalConfig(seeds=(1, 0, 2), gnn=SMALL.gnn, bootstrap_samples=BOOTSTRAP)
    out = run.evaluate(fixture.data_dir, config)
    assert out.production == "B1 GBDT"
    assert out.production_seed == 0
    assert out.production_val["B1 GBDT"] == pytest.approx(1.0)
    assert out.production_val["B2 GNN"] < 1.0 - 1e-9
    text = report.render(out)
    first = production_lines(text)[0]
    v1, v2 = out.production_val["B1 GBDT"], out.production_val["B2 GNN"]
    assert first.startswith("B1 GBDT, ")
    assert "at seed 0" in first
    assert f"B1 GBDT {v1:.3f}, B2 GNN {v2:.3f}" in first
    assert "mean" not in "\n".join(production_lines(text))


def test_render_production_line_names_model_and_validation_scores(results):
    """Fails if the production line lacks the model, the seed, both scores or the tie rule."""
    changed = dataclasses.replace(
        results,
        production="B2 GNN",
        production_seed=0,
        production_val={"B1 GBDT": 0.5, "B2 GNN": 0.75},
    )
    assert production_lines(report.render(changed))[0] == (
        "B2 GNN, the model `python -m rdl_engine.train` stores: the higher validation AUPRC "
        "at seed 0 (B1 GBDT 0.500, B2 GNN 0.750); a tie goes to B1 GBDT."
    )


def test_eval_config_requires_the_training_seed():
    """Fails if seeds without the training seed 0 are accepted, or ones with it are refused."""
    with pytest.raises(ValueError):
        run.EvalConfig(seeds=(1, 2))
    assert run.EvalConfig(seeds=(2, 0)).seeds == (2, 0)


@pytest.mark.parametrize(
    ("targets", "n_train", "share"),
    [((68, 12, 20), 68, "68%"), ((30, 10, 60), 30, "30%")],
)
def test_render_discloses_in_sample_train_scores(results, targets, n_train, share):
    """Fails if the in-sample disclosure is missing or its counts and share are not computed."""
    counts = {
        name: {**results.counts[name], "targets": n}
        for name, n in zip(("train", "val", "test"), targets, strict=True)
    }
    text = report.render(dataclasses.replace(results, counts=counts))
    assert production_lines(text)[1] == (
        "It is fitted on the train window and then scores every transaction, so the stored "
        f"scores of the {n_train} train-window transactions ({share} of 100) are in-sample "
        "predictions. Only the test window's scores are fully held out; the validation "
        "window chose the model."
    )


def test_missing_data_dir_prints_only_the_friendly_line(tmp_path):
    """Fails if a missing data folder prints anything but the friendly line, or writes the file."""
    root = Path(__file__).resolve().parents[3]
    out = tmp_path / "r.md"
    done = subprocess.run(
        [sys.executable, "-m", "evaluation.rdl.run", "--data-dir", str(tmp_path / "nowhere"),
         "--out", str(out)],
        cwd=root, capture_output=True, text=True, timeout=SUBPROCESS_LIMIT_SECONDS, check=False,
    )  # fmt: skip
    assert done.returncode == 1
    assert done.stdout == MISSING_MESSAGE + "\n"
    assert done.stderr == ""
    assert not out.exists()


ROWS_HEADER = "transaction_id,label,b0_rules,b1_gbdt_seed0,b1_gbdt_seed1,b2_gnn_seed0,b2_gnn_seed1"
ROWS_UNWRITABLE = "The rows file could not be written.\n"
GZIP_HEADER_MTIME = slice(4, 8)
GZIP_HEADER_FLAGS = 3
GZIP_FNAME_FLAG = 8


@pytest.fixture(scope="module")
def target_split(fixture):
    tables, labels = load_tables(fixture.data_dir), load_labels(fixture.data_dir)
    return build_splits(tables, labels)["test"]


def read_rows(path):
    """Header and cell rows of a plain rows file, split at LF only."""
    text = path.read_bytes().decode("utf-8")
    assert bytes([13]) not in path.read_bytes()
    lines = text.split("\n")
    assert lines[-1] == ""
    return lines[0], [line.split(",") for line in lines[1:-1]]


def run_main_with_rows(results, fixture, monkeypatch, rows_path, out):
    monkeypatch.setattr(run, "evaluate", lambda data_dir, config: results)
    argv = ["--data-dir", str(fixture.data_dir), "--out", str(out), "--rows", str(rows_path)]
    return run.main(argv)


def test_results_test_rows_follow_the_target_split_targets(results, target_split):
    """Catches rows in score order, labels not equal to y, or ids taken from the wrong rows."""
    rows = results.test_rows
    txn_ids = target_split.snapshot.transactions["txn_id"].to_numpy()[target_split.target_pos]
    assert rows.transaction_ids == tuple(int(i) for i in txn_ids)
    assert rows.labels == tuple(int(v) for v in target_split.y)
    assert len(rows.labels) > 0
    assert sum(rows.labels) == POSITIVES_PER_WINDOW


def test_results_test_rows_columns_are_b0_then_b1_then_b2_seeds(results):
    """Catches a wrong column name, seed order (seeds are 0, 1) or model order."""
    columns = ("b0_rules", "b1_gbdt_seed0", "b1_gbdt_seed1", "b2_gnn_seed0", "b2_gnn_seed1")
    assert tuple(results.test_rows.scores) == columns
    n = len(results.test_rows.labels)
    assert all(len(col) == n for col in results.test_rows.scores.values())


def test_column_average_precision_means_equal_the_reported_test_auprc(results):
    """Catches columns that are not the scores the report used (rounded, shuffled, wrong run)."""
    rows = results.test_rows
    ap = {c: average_precision(np.array(rows.labels), np.array(v)) for c, v in rows.scores.items()}
    groups = {
        "B0 rules": ["b0_rules"],
        "B1 GBDT": ["b1_gbdt_seed0", "b1_gbdt_seed1"],
        "B2 GNN": ["b2_gnn_seed0", "b2_gnn_seed1"],
    }
    for model, columns in groups.items():
        mean = sum(ap[c] for c in columns) / len(columns)
        assert mean == pytest.approx(results.metrics[model]["test_auprc"][0], abs=1e-12)


def test_main_with_rows_writes_plain_csv_and_the_same_report(
    results, fixture, tmp_path, monkeypatch
):
    """Catches a wrong header, CRLF, a changed report, or cells that are not the exact scores."""
    out, path = tmp_path / "r.md", tmp_path / "rows.csv"
    assert run_main_with_rows(results, fixture, monkeypatch, path, out) == 0
    assert out.read_bytes() == report.render(results).encode("utf-8")
    header, cells = read_rows(path)
    rows = results.test_rows
    assert header == ROWS_HEADER
    assert len(cells) == len(rows.labels)
    assert [int(c[0]) for c in cells] == list(rows.transaction_ids)
    assert [int(c[1]) for c in cells] == list(rows.labels)
    for i, column in enumerate(rows.scores.values(), start=2):
        assert [float(c[i]) for c in cells] == list(column)


def test_write_rows_writes_floats_that_round_trip_exactly(tmp_path):
    """Catches rounded or formatted scores, and repr of a numpy float written as text."""
    scores = (0.1 + 0.2, 1 / 3, 1e-17, 0.9999999999999999)
    rows = rdl_rows.TestRows(
        transaction_ids=(5, 3, 9, 1),
        labels=(0, 1, 0, 1),
        scores={"b0_rules": scores, "b1_gbdt_seed0": tuple(np.float64(s) for s in scores)},
    )
    path = tmp_path / "rows.csv"
    rdl_rows.write_rows(path, rows)
    header, cells = read_rows(path)
    assert header == "transaction_id,label,b0_rules,b1_gbdt_seed0"
    assert [c[0] for c in cells] == ["5", "3", "9", "1"]
    assert [float(c[2]) for c in cells] == list(scores)
    assert [c[2] for c in cells] == [repr(s) for s in scores]
    assert [c[3] for c in cells] == [repr(s) for s in scores]


def test_gz_rows_are_gzip_of_the_plain_csv_with_no_time_or_name(tmp_path, results):
    """Catches a gzip header with a timestamp or file name, or content unlike the plain CSV."""
    plain, first, second = (tmp_path / n for n in ("a.csv", "b.csv.gz", "c.csv.gz"))
    for path in (plain, first, second):
        rdl_rows.write_rows(path, results.test_rows)
    data = first.read_bytes()
    assert data[:2] == b"\x1f\x8b"
    assert data[GZIP_HEADER_MTIME] == bytes(4)
    assert data[GZIP_HEADER_FLAGS] & GZIP_FNAME_FLAG == 0
    assert gzip.decompress(data) == plain.read_bytes()
    assert second.read_bytes() == data
    assert plain.read_bytes()[:2] != b"\x1f\x8b"


def test_main_with_gz_rows_writes_a_gzip_file(results, fixture, tmp_path, monkeypatch):
    """Catches main ignoring the .gz suffix of --rows."""
    path = tmp_path / "rows.csv.gz"
    assert run_main_with_rows(results, fixture, monkeypatch, path, tmp_path / "r.md") == 0
    first_line = gzip.decompress(path.read_bytes()).decode("utf-8").split("\n")[0]
    assert first_line == ROWS_HEADER


def test_main_without_rows_writes_only_the_report(results, fixture, tmp_path, monkeypatch):
    """Catches a rows file written when --rows is not given."""
    monkeypatch.setattr(run, "evaluate", lambda data_dir, config: results)
    out = tmp_path / "r.md"
    assert run.main(["--data-dir", str(fixture.data_dir), "--out", str(out)]) == 0
    assert [p.name for p in tmp_path.iterdir()] == ["r.md"]


def test_main_rows_that_is_a_folder_is_one_line_failure(
    results, fixture, tmp_path, monkeypatch, capsys
):
    """Catches a traceback, a path or another message when the rows file cannot be written."""
    code = run_main_with_rows(results, fixture, monkeypatch, tmp_path, tmp_path / "r.md")
    assert code == 1
    assert _failure_line(capsys) == ROWS_UNWRITABLE
