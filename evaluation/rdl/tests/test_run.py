"""Tests for evaluation/rdl/run.py and report.py on the small hand-built data set."""

import dataclasses

import pytest

from evaluation.rdl import report, run
from rdl_engine.data import T1_TYPES
from rdl_engine.gnn import GnnConfig
from rdl_engine.tests.fixture_data import DATA_SNAPSHOT, write_fixture

MODELS = report.MODELS
SEEDS = (0, 1)
BOOTSTRAP = 20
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
