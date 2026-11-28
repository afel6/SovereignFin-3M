"""Tests for evaluation.core.runner: the run log (read_runs, append_run, pending)."""

import csv
from pathlib import Path

import pytest

from evaluation.core import runner
from evaluation.core.questions import Question


def q(n: int, kind: str = "tenk") -> Question:
    return Question(
        id=f"{kind}-{n}",
        kind=kind,
        question=f"text-{kind}-{n}",
        ticker="AAPL",
        gold_answer="gold",
        gold_number=None,
        gold_ids=(),
        source="src",
        db_snapshot="",
    )


def row(**over: str) -> dict[str, str]:
    base = dict.fromkeys(runner.RUN_COLUMNS, "")
    base.update(id="tenk-1", kind="tenk", arm="system", outcome="answered")
    return {**base, **over}


def seed(path: Path, rows: list[dict[str, str]]) -> None:
    """Write a runs file directly, without the code under test."""
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, runner.RUN_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


# ---- read_runs and append_run


def test_read_runs_of_a_missing_or_empty_file_is_empty(tmp_path) -> None:
    """Fails if a missing or zero-byte file raises."""
    assert runner.read_runs(tmp_path / "none.csv") == []
    empty = tmp_path / "empty.csv"
    empty.write_text("", encoding="utf-8")
    assert runner.read_runs(empty) == []


def test_read_runs_rejects_a_changed_header(tmp_path) -> None:
    """Fails if a foreign header is accepted or the message is not the constant."""
    path = tmp_path / "runs.csv"
    path.write_text("id,kind\nx,y\n", encoding="utf-8")
    with pytest.raises(ValueError) as caught:
        runner.read_runs(path)
    assert str(caught.value) == runner.RUNS_BAD_HEADER


def test_read_runs_skips_a_truncated_last_line(tmp_path) -> None:
    """Fails if a short last line breaks the read or is returned."""
    path = tmp_path / "runs.csv"
    seed(path, [row(id="tenk-1")])
    with path.open("a", encoding="utf-8", newline="") as handle:
        handle.write("tenk-2,tenk,sys")
    assert [r["id"] for r in runner.read_runs(path)] == ["tenk-1"]


def test_append_run_writes_the_header_once_and_round_trips_awkward_text(tmp_path) -> None:
    """Fails if the header repeats, awkward text changes, or CRLF is used."""
    path = tmp_path / "runs.csv"
    awkward = row(answer='He said "hi", then\nleft; ok', cited_ids="a;b")
    runner.append_run(path, awkward)
    runner.append_run(path, row(id="tenk-2"))
    raw = path.read_bytes()
    assert b"\r" not in raw
    assert raw.decode("utf-8").splitlines()[0] == ",".join(runner.RUN_COLUMNS)
    assert raw.count(b"cited_ids") == 1
    assert runner.read_runs(path) == [awkward, row(id="tenk-2")]


def test_append_run_writes_the_header_into_an_empty_file(tmp_path) -> None:
    """Fails if a zero-byte file gets a row without a header."""
    path = tmp_path / "runs.csv"
    path.write_text("", encoding="utf-8")
    runner.append_run(path, row())
    assert runner.read_runs(path) == [row()]


def test_append_run_starts_a_new_line_after_a_truncated_last_line(tmp_path) -> None:
    """Fails if the new row is glued to a truncated line or the old row is lost."""
    path = tmp_path / "runs.csv"
    seed(path, [row(id="tenk-1")])
    with path.open("a", encoding="utf-8", newline="") as handle:
        handle.write("tenk-2,tenk,sys")
    runner.append_run(path, row(id="tenk-3"))
    assert [r["id"] for r in runner.read_runs(path)] == ["tenk-1", "tenk-3"]
    assert path.read_text(encoding="utf-8").endswith("\n")


def test_append_run_leaves_the_file_closed(tmp_path) -> None:
    """Fails if the file stays open after a row (it cannot be deleted on Windows)."""
    path = tmp_path / "runs.csv"
    runner.append_run(path, row())
    path.unlink()
    assert not path.exists()


# ---- pending


QUESTIONS = [q(1), q(2, "sql"), q(3), q(4, "anomaly")]


def keys(pairs) -> list[tuple[str, str]]:
    return [(question.id, arm) for question, arm in pairs]


def test_pending_lists_system_before_baseline_and_baseline_only_for_tenk() -> None:
    """Fails if the baseline is asked on sql or anomaly, or the order differs."""
    pairs = runner.pending(QUESTIONS, [], ("system", "baseline"), frozenset())
    assert keys(pairs) == [
        ("tenk-1", "system"),
        ("tenk-1", "baseline"),
        ("sql-2", "system"),
        ("tenk-3", "system"),
        ("tenk-3", "baseline"),
        ("anomaly-4", "system"),
    ]
    assert pairs[0][0] is QUESTIONS[0]


def test_pending_follows_the_arms_given() -> None:
    """Fails if an arm outside `arms` is listed."""
    pairs = runner.pending(QUESTIONS, [], ("baseline",), frozenset())
    assert keys(pairs) == [("tenk-1", "baseline"), ("tenk-3", "baseline")]


@pytest.mark.parametrize("error", ["", "bad_output"])
def test_pending_treats_a_row_without_a_retryable_error_as_done(error) -> None:
    """Fails if an answered or permanently failed pair is asked again."""
    runs = [row(id="tenk-1", arm="system", error=error)]
    pairs = runner.pending([q(1)], runs, ("system",), frozenset())
    assert pairs == []


@pytest.mark.parametrize("error", ["rate_limited", "timeout", "http"])
def test_pending_asks_a_retryable_error_again(error) -> None:
    """Fails if a rate_limited, timeout or http row counts as done (RETRY_ERRORS has all three)."""
    runs = [row(id="tenk-1", arm="system", outcome="error", error=error)]
    assert keys(runner.pending([q(1)], runs, ("system",), frozenset())) == [("tenk-1", "system")]


def test_pending_uses_the_last_row_of_a_pair() -> None:
    """Fails if the first row, not the last, decides."""
    retried = [row(error="rate_limited"), row(error="")]
    assert runner.pending([q(1)], retried, ("system",), frozenset()) == []
    regressed = [row(error=""), row(error="timeout")]
    assert len(runner.pending([q(1)], regressed, ("system",), frozenset())) == 1


def test_pending_keeps_the_arms_apart() -> None:
    """Fails if a system row marks the baseline done."""
    runs = [row(id="tenk-1", arm="system")]
    both = ("system", "baseline")
    assert keys(runner.pending([q(1)], runs, both, frozenset())) == [("tenk-1", "baseline")]


def test_pending_asks_redo_ids_again_on_every_arm_and_only_those() -> None:
    """Fails if a redo id is skipped, or another id is redone."""
    both = ("system", "baseline")
    runs = [row(id=f"tenk-{n}", arm=arm) for n in (1, 3) for arm in both]
    pairs = runner.pending([q(1), q(3)], runs, both, frozenset({"tenk-3"}))
    assert keys(pairs) == [("tenk-3", "system"), ("tenk-3", "baseline")]


ALL_KINDS = [
    q(1),
    q(2, "two_source"),
    q(3, "sql"),
    q(4, "anomaly"),
    q(5, "heldout_sql"),
    q(6, "heldout_anomaly"),
]


def arm_ids(arm: str) -> list[str]:
    pairs = runner.pending(ALL_KINDS, [], runner.ARMS, frozenset())
    return [question.id for question, a in pairs if a == arm]


def test_pending_plans_the_system_arm_for_every_kind() -> None:
    """Fails if system skips a kind (e.g. a tenk-only or sql-less filter)."""
    assert arm_ids("system") == [x.id for x in ALL_KINDS]


def test_pending_plans_the_baseline_for_tenk_and_two_source_only() -> None:
    """Fails if the baseline stays tenk-only or also takes sql, anomaly or held-out kinds."""
    assert arm_ids("baseline") == ["tenk-1", "two_source-2"]


@pytest.mark.parametrize("arm", ["system_guard_off", "system_dense"])
def test_pending_plans_the_ablation_arms_for_tenk_only(arm) -> None:
    """Fails if an ablation arm is planned on two_source (as baseline is) or any non-tenk kind."""
    assert arm_ids(arm) == ["tenk-1"]


def test_pending_orders_by_question_then_arm_in_arms_order() -> None:
    """Fails if pairs are grouped by arm, or the arms follow the order given, not ARMS."""
    scrambled = ("system_dense", "baseline", "system_guard_off", "system")
    pairs = runner.pending([q(1), q(2, "two_source"), q(3)], [], scrambled, frozenset())
    assert keys(pairs) == [
        ("tenk-1", "system"),
        ("tenk-1", "baseline"),
        ("tenk-1", "system_guard_off"),
        ("tenk-1", "system_dense"),
        ("two_source-2", "system"),
        ("two_source-2", "baseline"),
        ("tenk-3", "system"),
        ("tenk-3", "baseline"),
        ("tenk-3", "system_guard_off"),
        ("tenk-3", "system_dense"),
    ]


def test_pending_keeps_an_ablation_arm_apart_from_the_system_arm() -> None:
    """Fails if a system row marks system_guard_off or system_dense done."""
    runs = [row(id="tenk-1", arm="system")]
    pairs = runner.pending(
        [q(1)], runs, ("system", "system_guard_off", "system_dense"), frozenset()
    )
    assert keys(pairs) == [("tenk-1", "system_guard_off"), ("tenk-1", "system_dense")]
