"""Tests for the question-set CLI options: sample sets, several question files and arm groups."""

import importlib.util
import re
from pathlib import Path

import pytest

from evaluation.core import __main__ as cli
from evaluation.core import db_gold, report
from evaluation.core import questions as qmod

_SPEC = importlib.util.spec_from_file_location(
    "cli_test_helpers", Path(__file__).with_name("test_cli.py")
)
helpers = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(helpers)
make_q, qfile, core_files = helpers.make_q, helpers.qfile, helpers.core_files
run_args, read_runs = helpers.run_args, helpers.read_runs
fake_run, db_calls, one_line = helpers.fake_run, helpers.db_calls, helpers.one_line
offline_engines, FakeConn = helpers.offline_engines, helpers.FakeConn


def write_set(path, *items):
    qmod.write_questions(path, list(items))
    return path


@pytest.fixture
def default_files(tmp_path, monkeypatch):
    """Three default question files in tmp_path: core and two-source exist, held-out is absent."""
    core = write_set(tmp_path / "d" / "core.csv", make_q("tenk-1", gold_number=5.0))
    two = write_set(tmp_path / "d" / "two.csv", make_q("two-vendors-AAA", kind="two_source"))
    held = tmp_path / "d" / "held.csv"
    monkeypatch.setattr(cli, "DEFAULT_QUESTION_FILES", (core, two, held))
    return core, two, held


@pytest.fixture
def report_ids(monkeypatch, fake_run):
    """The question ids each write_report call got."""
    seen = []
    monkeypatch.setattr(
        report, "write_report", lambda questions, runs, out: seen.append([q.id for q in questions])
    )
    return seen


@pytest.mark.parametrize(
    ("arm", "expected"),
    [
        ("both", ("system", "baseline")),
        ("system_guard_off", ("system_guard_off",)),
        ("system_dense", ("system_dense",)),
        ("ablation", ("system_guard_off", "system_dense")),
        ("all", ("system", "baseline", "system_guard_off", "system_dense")),
    ],
)
def test_arm_choice_selects_its_arms(qfile, tmp_path, fake_run, arm, expected) -> None:
    """Fails if --arm rejects a choice, ablation includes system or baseline, or all misses one."""
    calls, _ = fake_run
    assert cli.main(run_args(qfile, tmp_path / "out", "--dry-run", "--arm", arm)) == 0
    assert calls[0]["arms"] == expected


def test_run_concatenates_the_question_files_in_order(tmp_path, fake_run) -> None:
    """Fails if only the first file is read (nargs=1) or the files are read in another order."""
    calls, _ = fake_run
    a = write_set(tmp_path / "a.csv", make_q("tenk-1"), make_q("tenk-2"))
    b = write_set(tmp_path / "b.csv", make_q("tenk-3"))
    args = ["run", "--questions", str(a), str(b), "--out-dir", str(tmp_path / "o"), "--dry-run"]
    assert cli.main(args) == 0
    assert calls[0]["ids"] == ["tenk-1", "tenk-2", "tenk-3"]


def test_limit_and_ids_apply_to_the_concatenated_questions(tmp_path, fake_run) -> None:
    """Fails if --limit or --ids is applied per file instead of to the concatenation."""
    calls, _ = fake_run
    a = write_set(tmp_path / "a.csv", make_q("tenk-1"), make_q("tenk-2"))
    b = write_set(tmp_path / "b.csv", make_q("tenk-3"), make_q("tenk-4"))
    base = ["run", "--questions", str(a), str(b), "--out-dir", str(tmp_path / "o"), "--dry-run"]
    assert cli.main([*base, "--limit", "3"]) == 0
    assert calls[0]["ids"] == ["tenk-1", "tenk-2", "tenk-3"]
    assert cli.main([*base, "--ids", "tenk-4,tenk-1"]) == 0
    assert calls[1]["ids"] == ["tenk-1", "tenk-4"]


def test_a_question_id_in_two_files_is_one_stderr_line_and_exit_one(
    tmp_path, capsys, fake_run
) -> None:
    """Fails if a duplicate id across files is accepted, raises a traceback or still runs."""
    calls, _ = fake_run
    a = write_set(tmp_path / "a.csv", make_q("tenk-1"))
    b = write_set(tmp_path / "b.csv", make_q("tenk-2"), make_q("tenk-1"))
    args = ["run", "--questions", str(a), str(b), "--out-dir", str(tmp_path / "o"), "--dry-run"]
    assert cli.main(args) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert one_line(captured.err) == qmod.DUPLICATE_ID.format(id="tenk-1")
    assert calls == []


def test_run_report_covers_the_run_files_and_every_existing_default_file(
    default_files, report_ids, tmp_path
) -> None:
    """Fails if the report only gets the run's own files, or lists a missing default file."""
    core, _, _ = default_files
    assert cli.main(["run", "--questions", str(core), "--out-dir", str(tmp_path / "o")]) == 0
    assert report_ids == [["tenk-1", "two-vendors-AAA"]]


def test_run_report_lists_a_file_that_is_given_and_default_once_in_file_order(
    default_files, report_ids, tmp_path
) -> None:
    """Fails if a file that is both given and default is read twice (a duplicate id error)."""
    core, _, _ = default_files
    extra = write_set(tmp_path / "extra.csv", make_q("tenk-9"))
    args = ["run", "--questions", str(extra), str(core), "--out-dir", str(tmp_path / "o")]
    assert cli.main(args) == 0
    assert report_ids == [["tenk-9", "tenk-1", "two-vendors-AAA"]]


def test_run_report_is_not_limited_to_the_selected_questions(
    default_files, report_ids, tmp_path
) -> None:
    """Fails if --limit or --ids also cut the report's questions."""
    core, _, _ = default_files
    args = ["run", "--questions", str(core), "--out-dir", str(tmp_path / "o"), "--limit", "1"]
    assert cli.main(args) == 0
    assert report_ids == [["tenk-1", "two-vendors-AAA"]]


def test_report_command_defaults_to_every_existing_default_file(
    default_files, report_ids, tmp_path
) -> None:
    """Fails if report without --questions reads only questions.csv or a missing default file."""
    assert cli.main(["report", "--out-dir", str(tmp_path / "o")]) == 0
    assert report_ids == [["tenk-1", "two-vendors-AAA"]]


def test_report_command_reads_all_the_files_given_and_nothing_else(
    default_files, report_ids, tmp_path
) -> None:
    """Fails if report --questions takes one path only or adds default files to the given ones."""
    a = write_set(tmp_path / "a.csv", make_q("tenk-1"))
    b = write_set(tmp_path / "b.csv", make_q("tenk-2"))
    out = str(tmp_path / "o")
    assert cli.main(["report", "--questions", str(a), str(b), "--out-dir", out]) == 0
    assert report_ids == [["tenk-1", "tenk-2"]]


def test_dry_run_report_lists_the_two_source_and_held_out_sections(
    tmp_path, capsys, offline_engines, monkeypatch
) -> None:
    """Fails if the report after a run is built from the run's file alone (no default sets)."""
    core = write_set(tmp_path / "d" / "core.csv", make_q("tenk-1", gold_number=5.0))
    two = write_set(tmp_path / "d" / "two.csv", make_q("two-vendors-AAA", kind="two_source"))
    held = write_set(tmp_path / "d" / "held.csv", make_q("held-vendors-AAA", kind="heldout_sql"))
    monkeypatch.setattr(cli, "DEFAULT_QUESTION_FILES", (core, two, held))
    out = tmp_path / "out"
    assert cli.main(["run", "--questions", str(core), "--out-dir", str(out), "--dry-run"]) == 0
    capsys.readouterr()
    text = (out / "results.md").read_text(encoding="utf-8")
    assert "Two-source questions" in text
    assert "Held-out questions cover 1 companies" in text


def test_snapshot_check_gets_a_two_source_and_a_held_out_question(
    tmp_path, fake_run, db_calls
) -> None:
    """Fails if the check is limited to the sql and anomaly kinds of the first question set."""
    path = write_set(
        tmp_path / "s.csv",
        make_q("two-vendors-AAA", kind="two_source"),
        make_q("held-vendors-AAA", kind="heldout_sql"),
    )
    assert cli.main(["run", "--questions", str(path), "--out-dir", str(tmp_path / "o")]) == 0
    checks = [value for name, value in db_calls if name == "check"]
    assert checks == [(True, ["two-vendors-AAA", "held-vendors-AAA"])]


def test_no_snapshot_check_when_no_question_has_a_snapshot(tmp_path, fake_run, db_calls) -> None:
    """Fails if the database is opened for questions without a db_snapshot."""
    path = write_set(tmp_path / "s.csv", make_q("tenk-1"))
    assert cli.main(["run", "--questions", str(path), "--out-dir", str(tmp_path / "o")]) == 0
    assert [name for name, _ in db_calls] == ["ensure", "run"]


@pytest.fixture
def set_env(tmp_path, monkeypatch):
    """A fake database connection and recorders for sets.build_heldout / build_two_source."""
    from evaluation.core import sets

    seen = {"calls": []}
    conn = FakeConn([])
    seen["conn"] = conn
    held = [
        make_q("held-vendors-AAA", kind="heldout_sql", gold_number=3.0),
        make_q("held-late-AAA", kind="heldout_sql", gold_ids=("late_payments:AAA:v",)),
        make_q("held-anomalies-AAA", kind="heldout_anomaly", gold_ids=("t1",)),
    ]
    two = [make_q("two-vendors-AAA", kind="two_source", gold_number=1.0)]

    def build_heldout(connection, *args, **kwargs):
        seen["calls"].append(("heldout", connection is conn, args))
        return held

    def build_two_source(connection, core, *args, **kwargs):
        seen["calls"].append(("two_source", connection is conn, [q.id for q in core]))
        return two

    def forbidden(*args, **kwargs):
        raise AssertionError("the core sampling must not run for another set")

    monkeypatch.setattr(sets, "build_heldout", build_heldout)
    monkeypatch.setattr(sets, "build_two_source", build_two_source)
    monkeypatch.setattr(db_gold, "connect", lambda: conn)
    monkeypatch.setattr(db_gold, "build_db_questions", forbidden)
    monkeypatch.setattr(qmod, "sample_tenk", forbidden)
    monkeypatch.setattr(cli, "DEFAULT_HELDOUT", tmp_path / "default_held.csv")
    monkeypatch.setattr(cli, "DEFAULT_TWO_SOURCE", tmp_path / "default_two.csv")
    return seen, held, two


def test_sample_set_heldout_builds_the_held_out_set_and_prints_one_line(
    tmp_path, capsys, set_env
) -> None:
    """Fails if --set heldout runs the core sampling or build_two_source, or lists absent kinds."""
    seen, held, _ = set_env
    out = tmp_path / "made" / "held.csv"
    assert cli.main(["sample", "--set", "heldout", "--out", str(out)]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    line = one_line(captured.out)
    assert line.startswith("Wrote 3 questions (")
    assert line.endswith(f" to {out}")
    assert re.search(r"heldout_sql\D*2", line)
    assert re.search(r"heldout_anomaly\D*1", line)
    assert not re.search(r"\b(tenk|two_source|sql|anomaly)\b", line)
    assert seen["calls"] == [("heldout", True, ())]
    assert seen["conn"].closed
    assert qmod.read_questions(out) == held


def test_sample_set_heldout_writes_the_default_held_out_file_without_out(capsys, set_env) -> None:
    """Fails if the held-out set goes to questions.csv or questions_two_source.csv by default."""
    assert cli.main(["sample", "--set", "heldout"]) == 0
    capsys.readouterr()
    assert qmod.read_questions(cli.DEFAULT_HELDOUT) == set_env[1]
    assert not cli.DEFAULT_TWO_SOURCE.exists()


def test_sample_set_two_source_builds_from_the_core_questions_and_prints_one_line(
    tmp_path, capsys, set_env, qfile
) -> None:
    """Fails if --set two_source ignores --questions, runs build_heldout, or lists absent kinds."""
    seen, _, two = set_env
    out = tmp_path / "made" / "two.csv"
    args = ["sample", "--set", "two_source", "--questions", str(qfile), "--out", str(out)]
    assert cli.main(args) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    line = one_line(captured.out)
    assert line.startswith("Wrote 1 questions (")
    assert re.search(r"two_source\D*1", line)
    assert not re.search(r"\b(tenk|sql|anomaly|heldout_sql)\b", line)
    assert seen["calls"] == [("two_source", True, ["tenk-1", "tenk-2", "sql-vendors-AAA"])]
    assert seen["conn"].closed
    assert qmod.read_questions(out) == two


def test_sample_set_two_source_writes_the_default_two_source_file_without_out(
    capsys, set_env, qfile
) -> None:
    """Fails if the two-source set is written to the held-out or core default file."""
    assert cli.main(["sample", "--set", "two_source", "--questions", str(qfile)]) == 0
    capsys.readouterr()
    assert qmod.read_questions(cli.DEFAULT_TWO_SOURCE) == set_env[2]
    assert not cli.DEFAULT_HELDOUT.exists()


def test_dry_run_report_leaves_out_a_default_file_that_copies_the_run_file(
    tmp_path, capsys, offline_engines, monkeypatch
) -> None:
    """Fails if a default file sharing ids with the run's file is added again (duplicate id), or a
    default file with distinct ids is dropped."""
    core = write_set(tmp_path / "d" / "core.csv", make_q("tenk-1", gold_number=5.0))
    two = write_set(tmp_path / "d" / "two.csv", make_q("two-vendors-AAA", kind="two_source"))
    held = tmp_path / "d" / "held.csv"
    monkeypatch.setattr(cli, "DEFAULT_QUESTION_FILES", (core, two, held))
    copy = write_set(tmp_path / "copy.csv", make_q("tenk-1", gold_number=5.0))
    out = tmp_path / "out"
    assert cli.main(["run", "--questions", str(copy), "--out-dir", str(out), "--dry-run"]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    text = (out / "results.md").read_text(encoding="utf-8")
    assert "Two-source questions" in text
    assert "two_source 1" in text
    assert "appears in two question files" not in text
