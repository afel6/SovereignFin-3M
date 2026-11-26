"""Tests for rdl_engine/train.py: model choice, the rows written, and the command line."""

import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from database.queries import DatabaseUnavailableError, QueryError
from rdl_engine import api, data, dataset, gbdt, gnn, store, train
from rdl_engine.gnn import GnnConfig
from rdl_engine.tests.fixture_data import DATA_SNAPSHOT, oracle, positive_ids, write_fixture

OWNER_URL = "postgresql://owner:" + "pass" + "word123@host/db"
SMALL_GNN = GnnConfig(hidden=8, epochs=3, eval_every=1)
VERSIONS = {"rdl-gbdt-r1", "rdl-gnn-r1"}
ENV_NAME = "DATABASE_URL_OWNER"
REPO_ROOT = Path(__file__).resolve().parents[2]
SUBPROCESS_LIMIT_SECONDS = 300
TRAIN_NOTE_TAIL = "rows whose stored data_snapshot is newer were kept"


class Recorder:
    """Stands in for store.write_scores and keeps every call."""

    def __init__(self):
        self.calls = []

    def __call__(self, owner_url, txn_ids, scores, reasons, model_version, data_snapshot):
        self.calls.append(
            (owner_url, list(txn_ids), list(scores), list(reasons), model_version, data_snapshot)
        )
        return len(self.calls[-1][1])


@pytest.fixture(scope="module")
def fixture(tmp_path_factory):
    return write_fixture(tmp_path_factory.mktemp("rdl_train"))


@pytest.fixture(scope="module")
def real_run(fixture):
    """One real run (small GNN) with the database write replaced by a recorder."""
    recorder = Recorder()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(store, "write_scores", recorder)
        report = train.run(OWNER_URL, fixture.data_dir, train.TrainConfig(gnn=SMALL_GNN))
    return report, recorder


def test_model_version_name():
    """Fails if the version string drops the revision or reorders the parts."""
    assert train.model_version("gbdt") == "rdl-gbdt-r1"
    assert train.model_version("gnn") == "rdl-gnn-r1"


def test_run_writes_every_transaction_once(fixture, real_run):
    """Fails if rows are skipped or repeated, scores leave [0, 1] or reasons are not strings."""
    _, recorder = real_run
    assert len(recorder.calls) == 1
    url, ids, scores, reasons, version, snapshot = recorder.calls[0]
    assert url == OWNER_URL
    assert sorted(int(i) for i in ids) == list(range(1, fixture.n_transactions + 1))
    assert len(scores) == len(reasons) == len(ids)
    assert all(0.0 <= s <= 1.0 for s in scores)
    assert all(isinstance(r, list) and all(isinstance(x, str) for x in r) for r in reasons)
    assert version in VERSIONS
    assert snapshot == DATA_SNAPSHOT


def test_run_report_counts_match_the_splits(fixture, real_run):
    """Fails if n_train or n_test count rows instead of the targets of each window."""
    report, recorder = real_run
    splits = dataset.build_splits(
        data.load_tables(fixture.data_dir), data.load_labels(fixture.data_dir)
    )
    assert report.n_train == len(splits["train"].target_pos)
    assert report.n_test == len(splits["test"].target_pos)
    assert report.model_version == recorder.calls[0][4]
    assert 0.0 <= report.auprc <= 1.0


def test_run_notes_name_choice_and_row_counts(fixture, real_run):
    """Fails if the note omits the chosen model, the written count or the kept-newer remark."""
    report, recorder = real_run
    chosen = recorder.calls[0][4].split("-")[1]
    n = fixture.n_transactions
    assert report.notes.startswith(f"chose {chosen} (val AUPRC gbdt ")
    assert f"wrote {n} of {n} rows" in report.notes
    assert report.notes.endswith(TRAIN_NOTE_TAIL)


@pytest.mark.parametrize(
    ("gbdt_flip", "gnn_flip", "expected"),
    [(False, True, "rdl-gbdt-r1"), (True, False, "rdl-gnn-r1"), (False, False, "rdl-gbdt-r1")],
    ids=["gbdt-better", "gnn-better", "tie-goes-to-gbdt"],
)
def test_run_chooses_the_higher_validation_auprc(
    fixture, monkeypatch, gbdt_flip, gnn_flip, expected
):
    """Fails if the test split decides the choice, the lower model wins or a tie goes to the GNN."""
    positives = positive_ids(fixture)
    recorder = Recorder()
    monkeypatch.setattr(store, "write_scores", recorder)
    monkeypatch.setattr(gbdt, "fit_gbdt", lambda *a, **k: "gbdt-model")
    monkeypatch.setattr(gnn, "fit_gnn", lambda *a, **k: "gnn-model")
    monkeypatch.setattr(
        gbdt, "predict_gbdt", lambda model, f: oracle(f.index, positives, gbdt_flip)
    )

    def predict_gnn(model, graph):
        n = graph["transaction"].x.shape[0]
        return oracle(np.arange(1, n + 1), positives, gnn_flip)

    monkeypatch.setattr(gnn, "predict_gnn", predict_gnn)
    report = train.run(OWNER_URL, fixture.data_dir, train.TrainConfig(gnn=SMALL_GNN))
    _, ids, scores, _, version, _ = recorder.calls[0]
    order = np.argsort(np.asarray(ids))
    assert version == expected == report.model_version
    assert report.auprc == pytest.approx(1.0)
    expected_scores = oracle(np.sort(np.asarray(ids)), positives, False)
    assert np.asarray(scores)[order] == pytest.approx(expected_scores)


# main


def run_main(capsys, argv=()):
    code = train.main(list(argv))
    captured = capsys.readouterr()
    return code, captured.out + captured.err


@pytest.mark.parametrize("flag", ["--help", "-h"])
def test_main_help_prints_usage_and_starts_nothing(monkeypatch, capsys, flag):
    """Fails if help trains, reads the owner URL, prints to stderr or exits non-zero."""
    monkeypatch.setenv(ENV_NAME, OWNER_URL)
    monkeypatch.setattr(train, "run", lambda *a, **k: pytest.fail("run must not start"))
    code = train.main([flag])
    captured = capsys.readouterr()
    assert code == 0
    assert "python -m rdl_engine.train" in captured.out
    assert ENV_NAME in captured.out
    assert captured.err == ""


@pytest.mark.parametrize(
    "argv", [["--foo"], ["--foo", "--help"], ["--foo", "bar"], ["--help", "--foo"]]
)
def test_main_unknown_argument_is_one_stderr_line_and_starts_nothing(monkeypatch, capsys, argv):
    """Fails if an unknown argument trains, reads the owner URL first, or names another argument."""
    monkeypatch.setenv(ENV_NAME, OWNER_URL)
    monkeypatch.setattr(train, "run", lambda *a, **k: pytest.fail("run must not start"))
    code = train.main(argv)
    captured = capsys.readouterr()
    assert code == 2
    assert captured.out == ""
    assert captured.err == "Unknown argument: --foo. Run with --help to see the usage.\n"


@pytest.mark.parametrize("value", [None, ""], ids=["unset", "empty"])
def test_main_needs_owner_url(monkeypatch, capsys, value):
    """Fails if a missing owner URL still runs, prints another text or exits 0."""
    if value is None:
        monkeypatch.delenv(ENV_NAME, raising=False)
    else:
        monkeypatch.setenv(ENV_NAME, value)
    monkeypatch.setattr(train, "run", lambda *a, **k: pytest.fail("run must not start"))
    code, text = run_main(capsys)
    assert code == 1
    assert text == "DATABASE_URL_OWNER is not set.\n"


@pytest.mark.parametrize(
    "error",
    [
        data.DataFilesError("Synthetic data files are missing; run the generator."),
        QueryError("Writing anomaly scores failed."),
        DatabaseUnavailableError("The database is unavailable."),
    ],
    ids=["data-files", "query", "unavailable"],
)
def test_main_prints_one_line_for_expected_failures(monkeypatch, capsys, error):
    """Fails if an expected failure shows a traceback, several lines or exits 0."""
    monkeypatch.setenv(ENV_NAME, OWNER_URL)

    def failing(*args, **kwargs):
        raise error

    monkeypatch.setattr(train, "run", failing)
    code, text = run_main(capsys)
    assert code == 1
    assert text == str(error) + "\n"
    assert "Traceback" not in text


def test_main_success_prints_one_scored_line(monkeypatch, capsys):
    """Fails if the line misses the model, the 3-decimal AUPRC or the notes, or exits non-zero."""
    monkeypatch.setenv(ENV_NAME, OWNER_URL)
    seen = []
    report = api.TrainReport(
        model_version="rdl-gbdt-r1", auprc=0.81234, n_train=5, n_test=4, notes="chose gbdt (x)"
    )

    def fake_run(db_url, *args, **kwargs):
        seen.append(db_url)
        return report

    monkeypatch.setattr(train, "run", fake_run)
    code, text = run_main(capsys)
    assert code == 0
    assert seen == [OWNER_URL]
    assert text == "Scored all transactions with rdl-gbdt-r1 (test AUPRC 0.812); chose gbdt (x)\n"
    assert OWNER_URL not in text


def _run_python(*args, env=None):
    return subprocess.run(
        [sys.executable, *args],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=SUBPROCESS_LIMIT_SECONDS,
    )


def test_command_line_without_owner_url_prints_one_line_and_nothing_else():
    """Fails if a library warning reaches stderr or the message or exit code differs."""
    env = {k: v for k, v in os.environ.items() if k != ENV_NAME}
    result = _run_python("-m", "rdl_engine.train", env=env)
    assert result.returncode == 1
    assert result.stdout == "DATABASE_URL_OWNER is not set.\n"
    assert result.stderr == ""


@pytest.mark.parametrize("module", ["rdl_engine.graph", "rdl_engine.gnn"])
def test_importing_a_module_prints_nothing(module):
    """Fails if importing the module emits a warning or any output."""
    result = _run_python("-c", f"import {module}")
    assert result.returncode == 0
    assert result.stdout == ""
    assert result.stderr == ""
