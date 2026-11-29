"""Tests for evaluation.core.runner: run()."""

import csv
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import pytest

import database.queries
import orchestrator.graph
import rag_engine.api
import rag_engine.store as store
from evaluation.core import arms, replies, runner
from evaluation.core.questions import Question
from evaluation.core.tests.conftest import LINE_KEYS, TRACE, read_replies, response, row
from orchestrator import llm
from orchestrator.api_contract import TRACE_ORDER, Citation

CLOCK_START = 100.0
OK = arms.ArmResult("answered", "", "ans", ("c1", "c2"), ("rag", "sql"), ("w1", "w2"))


def err(kind: str) -> arms.ArmResult:
    return arms.ArmResult("error", kind, "", (), (), ())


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


def seed(path: Path, rows: list[dict[str, str]]) -> None:
    """Write a runs file directly, without the code under test."""
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, runner.RUN_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


# ---- run


class Clock:
    def __init__(self) -> None:
        self.mono = CLOCK_START
        self.perf = 0.0
        self.sleeps: list[float] = []
        self.sleep_moves_perf = True

    def advance(self, seconds: float) -> None:
        self.mono += seconds
        self.perf += seconds

    def sleep(self, seconds: float) -> None:
        """The harness's pacing sleep."""
        self.sleeps.append(seconds)
        self.mono += seconds
        if self.sleep_moves_perf:
            self.perf += seconds

    def llm_sleep(self, seconds: float) -> None:
        """The LLM client's own backoff sleep."""
        self.advance(seconds)


@dataclass
class Bench:
    path: Path
    clock: Clock = field(default_factory=Clock)
    calls: list[tuple] = field(default_factory=list)
    script: dict = field(default_factory=dict)
    statuses: deque = field(default_factory=deque)
    graphs: object = field(default_factory=object)

    def asks(self, arm: str | None = None) -> list[tuple]:
        return [c for c in self.calls if c[0] == "ask" and arm in (None, c[1])]

    def names(self) -> list[str]:
        return [c[0] for c in self.calls]


def steps(*items: tuple[str, object], result: arms.ArmResult = OK):
    """An ask that works, calls the LLM client's attempt, or sleeps, in the order given."""

    def run(bench: Bench) -> arms.ArmResult:
        for kind, value in items:
            if kind == "work":
                bench.clock.advance(value)
            elif kind == "attempt":
                bench.statuses.append(value)
                llm._attempt(None, b"")
            else:
                llm._sleep(value)
        return result

    return run


@pytest.fixture
def bench(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Bench:
    """Fake graphs, engines, arms, clocks and the HTTP attempt; rows go to tmp_path."""
    b = Bench(path=tmp_path / "runs.csv")

    def ask(arm: str):
        def call(*args):
            graphs = args[0] if arm == "system" else None
            question, deadline = args[-2], args[-1]
            b.calls.append(("ask", arm, graphs, question, deadline))
            item = b.script.get((arm, question), OK)
            if isinstance(item, BaseException):
                raise item
            return item(b) if callable(item) else item

        return call

    def build_graphs(checkpointer, **options):
        b.calls.append(("build", checkpointer, options))
        return b.graphs if not options else ("graphs", tuple(sorted(options.items())))

    def search(*args, **kwargs):
        b.calls.append(("search", args, kwargs))
        b.clock.perf += 50.0  # the warm-up is slow and must not show in any latency

    def version() -> str:
        b.calls.append(("code_version",))
        return "v1"

    def now() -> datetime:
        return datetime(2026, 11, 26, 10, 15, 0, 999999, tzinfo=UTC)

    def attempt(endpoint, body):
        return (b.statuses.popleft() if b.statuses else 200), b""

    monkeypatch.setattr(runner, "code_version", version)
    monkeypatch.setattr(runner, "_utc_now", now)
    monkeypatch.setattr(runner, "_sleep", b.clock.sleep)
    monkeypatch.setattr(runner, "_monotonic", lambda: b.clock.mono)
    monkeypatch.setattr(runner, "_perf_counter", lambda: b.clock.perf)
    monkeypatch.setattr(orchestrator.graph, "build_graphs", build_graphs)
    monkeypatch.setattr(rag_engine.api, "search", search)
    monkeypatch.setattr(arms, "ask_system", ask("system"))
    monkeypatch.setattr(arms, "ask_baseline", ask("baseline"))
    monkeypatch.setattr(llm, "_attempt", attempt)
    monkeypatch.setattr(llm, "_sleep", b.clock.llm_sleep)
    return b


def test_run_with_nothing_pending_builds_nothing(bench) -> None:
    """Fails if graphs are built, the warm-up runs or the version is read for no ask."""
    seed(bench.path, [row(id="tenk-1", arm="system"), row(id="tenk-1", arm="baseline")])
    counts = runner.run([q(1)], bench.path, arms=("system", "baseline"))
    assert counts == runner.RunCounts(0, 2, 0)
    assert bench.calls == []
    assert not replies_of(bench).exists()


def test_run_counts_skipped_pairs_and_asks_only_the_rest(bench) -> None:
    """Fails if done pairs are asked again or not counted as skipped."""
    seed(
        bench.path,
        [row(id="tenk-1", arm="system"), row(id="tenk-1", arm="baseline"), row(id="tenk-2")],
    )
    counts = runner.run([q(1), q(2)], bench.path, arms=("system", "baseline"))
    assert counts == runner.RunCounts(1, 3, 0)
    assert [(c[1], c[3]) for c in bench.asks()] == [("baseline", "text-tenk-2")]


def test_run_warms_up_once_and_builds_graphs_once(bench) -> None:
    """Fails if the warm-up or graph build repeats or is taken from the wrong arguments."""
    runner.run([q(1), q(2)], bench.path, arms=("system",))
    assert bench.names().count("search") == 1
    assert bench.names().count("build") == 1
    assert bench.names().index("search") < bench.names().index("ask")
    search = next(c for c in bench.calls if c[0] == "search")
    assert search[1:] == (("total net sales", None, 1), {})
    assert next(c for c in bench.calls if c[0] == "build")[1] is None
    assert {c[2] for c in bench.asks("system")} == {bench.graphs}


def test_run_does_not_build_graphs_when_only_baseline_asks_are_pending(bench) -> None:
    """Fails if graphs are built for a baseline-only run (the warm-up still runs)."""
    runner.run([q(1)], bench.path, arms=("baseline",))
    assert "build" not in bench.names()
    assert "search" in bench.names()
    assert bench.asks("baseline")[0][2] is None


def test_run_does_not_ask_the_baseline_on_sql_or_anomaly(bench) -> None:
    """Fails if the baseline runs on a non-tenk question."""
    runner.run([q(1, "sql"), q(2, "anomaly")], bench.path, arms=("system", "baseline"))
    assert bench.asks("baseline") == []
    assert [c[3] for c in bench.asks("system")] == ["text-sql-1", "text-anomaly-2"]


def test_run_asks_in_order_and_appends_each_row_once(bench) -> None:
    """Fails if the order differs or a row is appended twice."""
    counts = runner.run([q(1), q(2, "sql")], bench.path, arms=("system", "baseline"))
    rows = runner.read_runs(bench.path)
    assert counts == runner.RunCounts(3, 0, 0)
    assert [(r["id"], r["arm"]) for r in rows] == [
        ("tenk-1", "system"),
        ("tenk-1", "baseline"),
        ("sql-2", "system"),
    ]


def test_run_writes_every_column_of_a_row(bench) -> None:
    """Fails if a column is missing or written in another format."""
    runner.run([q(1)], bench.path, arms=("system",), llm_label="fast|strong")
    (written,) = runner.read_runs(bench.path)
    assert written == {
        "id": "tenk-1",
        "kind": "tenk",
        "arm": "system",
        "outcome": "answered",
        "error": "",
        "answer": "ans",
        "cited_ids": "c1;c2",
        "route": "rag;sql",
        "warnings": "w1;w2",
        "latency_ms": "0",
        "backoff_429_ms": "0",
        "llm_attempts": "0",
        "rate_limited_attempts": "0",
        "llm": "fast|strong",
        "started_at": "2026-11-26T10:15:00Z",
        "code_version": "v1",
    }


def test_run_looks_up_the_start_time_and_version_once_per_row_before_its_ask(
    bench, monkeypatch
) -> None:
    """Fails if the version or time is taken once per run, or inside the timed ask."""
    versions = iter(["aaa1111", "bbb2222-dirty"])
    starts = iter(datetime(2026, 11, 26, 10, 15, s, 500000, tzinfo=UTC) for s in (1, 2))

    def version() -> str:
        bench.calls.append(("code_version",))
        return next(versions)

    monkeypatch.setattr(runner, "code_version", version)
    monkeypatch.setattr(runner, "_utc_now", lambda: next(starts))
    runner.run([q(1), q(2)], bench.path, arms=("system",))
    first, second = runner.read_runs(bench.path)
    assert (first["started_at"], first["code_version"]) == ("2026-11-26T10:15:01Z", "aaa1111")
    assert (second["started_at"], second["code_version"]) == (
        "2026-11-26T10:15:02Z",
        "bbb2222-dirty",
    )
    assert [n for n in bench.names() if n in ("code_version", "ask")] == [
        "code_version", "ask", "code_version", "ask",
    ]  # fmt: skip


def test_run_labels_a_run_stub_by_default(bench) -> None:
    """Fails if the default llm label is not stub."""
    runner.run([q(1)], bench.path, arms=("system",))
    assert runner.read_runs(bench.path)[0]["llm"] == "stub"


def test_run_gives_each_ask_its_own_deadline_from_the_monotonic_clock(bench) -> None:
    """Fails if the deadline is not now + 88 s, or is taken once for the whole run."""
    bench.script[("system", "text-tenk-1")] = steps(("work", 2.0))
    runner.run([q(1), q(2)], bench.path, arms=("system",))
    assert [c[4] for c in bench.asks()] == [CLOCK_START + 88.0, CLOCK_START + 2.0 + 88.0]


def test_run_latency_leaves_out_the_pacing_wait(bench) -> None:
    """Fails if the pacing sleep is counted in latency_ms, or the pacer is not shared by asks."""
    bench.script[("system", "text-sql-1")] = steps(("work", 2.0), ("attempt", 200))
    bench.script[("system", "text-sql-2")] = steps(("work", 1.0), ("attempt", 200))
    runner.run([q(1, "sql"), q(2, "sql")], bench.path, delay_s=3.0)
    first, second = runner.read_runs(bench.path)
    assert bench.clock.sleeps == [2.0]
    assert (first["latency_ms"], second["latency_ms"]) == ("2000", "1000")
    assert (first["llm_attempts"], second["llm_attempts"]) == ("1", "1")


def test_run_latency_never_goes_below_zero(bench) -> None:
    """Fails if a larger pacing wait than elapsed time gives a negative latency."""
    bench.clock.sleep_moves_perf = False
    bench.script[("system", "text-sql-1")] = steps(("attempt", 200))
    bench.script[("system", "text-sql-2")] = steps(("attempt", 200))
    runner.run([q(1, "sql"), q(2, "sql")], bench.path, delay_s=3.0)
    assert runner.read_runs(bench.path)[1]["latency_ms"] == "0"


def test_run_keeps_the_429_backoff_in_latency_and_in_its_own_column(bench) -> None:
    """Fails if the backoff is dropped from latency, not reported, or attempts are miscounted."""
    bench.script[("system", "text-sql-1")] = steps(
        ("work", 0.5), ("attempt", 429), ("sleep", 1.0), ("attempt", 200)
    )
    runner.run([q(1, "sql")], bench.path, delay_s=3.0)
    (written,) = runner.read_runs(bench.path)
    assert written["latency_ms"] == "1500"
    assert written["backoff_429_ms"] == "1000"
    assert (written["llm_attempts"], written["rate_limited_attempts"]) == ("2", "1")


def test_run_does_not_report_a_500_backoff_as_429_backoff(bench) -> None:
    """Fails if the backoff after a 500 lands in backoff_429_ms."""
    bench.script[("system", "text-sql-1")] = steps(
        ("attempt", 500), ("sleep", 1.0), ("attempt", 200)
    )
    runner.run([q(1, "sql")], bench.path, delay_s=0.0)
    (written,) = runner.read_runs(bench.path)
    assert (written["backoff_429_ms"], written["rate_limited_attempts"]) == ("0", "0")
    assert written["llm_attempts"] == "2"


def test_run_counts_error_rows_and_writes_their_error(bench) -> None:
    """Fails if error rows are not counted or the kind is not written."""
    bench.script[("system", "text-tenk-1")] = err("http")
    counts = runner.run([q(1), q(2)], bench.path, arms=("system",))
    assert counts == runner.RunCounts(2, 0, 1)
    first = runner.read_runs(bench.path)[0]
    assert (first["outcome"], first["error"], first["answer"]) == ("error", "http", "")


@pytest.mark.parametrize(
    "error",
    [
        store.RetrievalError("down"),
        database.queries.QueryError("bad"),
        llm.LLMError("not_configured", "no key"),
    ],
)
def test_run_propagates_engine_and_configuration_errors_without_a_row(bench, error) -> None:
    """Fails if the error is swallowed, a row is written for it, or the hooks stay on."""
    bench.script[("system", "text-tenk-2")] = error
    original = (llm._attempt, llm._sleep)
    with pytest.raises(type(error)):
        runner.run([q(1), q(2), q(3)], bench.path, arms=("system",))
    assert [r["id"] for r in runner.read_runs(bench.path)] == ["tenk-1"]
    assert [line["id"] for line in read_replies(replies_of(bench))] == ["tenk-1"]
    assert (llm._attempt, llm._sleep) == original


def test_run_raises_a_storm_after_three_rate_limited_rows_and_keeps_them(bench) -> None:
    """Fails if the storm comes after 2 or 4 rows, or the rows are lost."""
    for n in range(1, 6):
        bench.script[("system", f"text-tenk-{n}")] = err("rate_limited")
    with pytest.raises(llm.LLMError) as caught:
        runner.run([q(n) for n in range(1, 6)], bench.path, arms=("system",))
    assert caught.value.kind == "rate_limited"
    assert str(caught.value) == runner.RATE_LIMIT_STORM
    assert len(bench.asks()) == 3
    assert len(runner.read_runs(bench.path)) == 3


@pytest.mark.parametrize(
    "kinds",
    [
        ["rate_limited", "rate_limited", "", "rate_limited", "rate_limited"],
        ["rate_limited", "timeout", "bad_output", "rate_limited", "http"],
        ["rate_limited", "rate_limited", "bad_output", "timeout", "http"],
    ],
)
def test_run_raises_no_storm_when_the_rate_limited_rows_are_not_consecutive(bench, kinds) -> None:
    """Fails if retryable rows are counted across a row that is not retryable (bad_output is final).

    A bad_output error stays final; the storm counts consecutive RETRY_ERRORS only.
    """
    for n, kind in enumerate(kinds, start=1):
        bench.script[("system", f"text-tenk-{n}")] = err(kind) if kind else OK
    counts = runner.run([q(n) for n in range(1, len(kinds) + 1)], bench.path, arms=("system",))
    assert counts.asked == len(kinds)
    assert counts.errors == sum(1 for kind in kinds if kind)


def test_run_asks_rate_limited_pairs_again_on_the_next_run(bench) -> None:
    """Fails if a rate_limited row counts as done on resume, or the new row replaces the old."""
    bench.script[("system", "text-tenk-1")] = err("rate_limited")
    runner.run([q(1), q(2)], bench.path, arms=("system",))
    bench.script.clear()
    bench.calls.clear()
    counts = runner.run([q(1), q(2)], bench.path, arms=("system",))
    assert counts == runner.RunCounts(1, 1, 0)
    assert [c[3] for c in bench.asks()] == ["text-tenk-1"]
    rows = runner.read_runs(bench.path)
    assert [(r["id"], r["error"]) for r in rows] == [
        ("tenk-1", "rate_limited"),
        ("tenk-2", ""),
        ("tenk-1", ""),
    ]


def test_run_asks_redo_ids_again(bench) -> None:
    """Fails if a done id in redo_ids is skipped."""
    seed(bench.path, [row(id="tenk-1", arm="system"), row(id="tenk-2", arm="system")])
    counts = runner.run([q(1), q(2)], bench.path, arms=("system",), redo_ids=frozenset({"tenk-2"}))
    assert counts == runner.RunCounts(1, 1, 0)
    assert [c[3] for c in bench.asks()] == ["text-tenk-2"]


def test_run_after_a_truncated_last_line_keeps_rows_separate(bench) -> None:
    """Fails if a truncated last line breaks resume or is glued to the next row."""
    seed(bench.path, [row(id="tenk-1", arm="system")])
    with bench.path.open("a", encoding="utf-8", newline="") as handle:
        handle.write("tenk-2,tenk,sys")
    counts = runner.run([q(1), q(2)], bench.path, arms=("system",))
    assert counts == runner.RunCounts(1, 1, 0)
    assert [r["id"] for r in runner.read_runs(bench.path)] == ["tenk-1", "tenk-2"]
    assert b"\r" not in bench.path.read_bytes()


def test_run_restores_the_llm_hooks_after_a_normal_run(bench) -> None:
    """Fails if the hooks stay installed after the run."""
    original = (llm._attempt, llm._sleep)
    runner.run([q(1)], bench.path, arms=("system",))
    assert (llm._attempt, llm._sleep) == original


@pytest.mark.parametrize(
    "kinds",
    [
        ["http", "timeout", "rate_limited"],
        ["http", "http", "http"],
        ["timeout", "timeout", "timeout"],
        ["rate_limited", "http", "timeout"],
    ],
)
def test_run_raises_the_storm_after_three_consecutive_retryable_errors_of_any_kind(
    bench, kinds
) -> None:
    """Fails if the storm only counts rate_limited, or needs the same kind three times.

    Three consecutive asks whose error is in RETRY_ERRORS stop the run.
    """
    for n, kind in enumerate(kinds, start=1):
        bench.script[("system", f"text-tenk-{n}")] = err(kind)
    with pytest.raises(llm.LLMError) as caught:
        runner.run([q(n) for n in range(1, 6)], bench.path, arms=("system",))
    assert (caught.value.kind, str(caught.value)) == ("rate_limited", runner.RATE_LIMIT_STORM)
    assert len(bench.asks()) == 3
    assert [r["error"] for r in runner.read_runs(bench.path)] == kinds


def test_run_bad_output_resets_the_storm_count(bench) -> None:
    """Fails if a bad_output error does not reset the count (two retryable, then two more)."""
    kinds = ["http", "timeout", "bad_output", "http", "timeout"]
    for n, kind in enumerate(kinds, start=1):
        bench.script[("system", f"text-tenk-{n}")] = err(kind)
    counts = runner.run([q(n) for n in range(1, 6)], bench.path, arms=("system",))
    assert counts == runner.RunCounts(5, 0, 5)


def test_run_asks_http_pairs_again_on_the_next_run(bench) -> None:
    """Fails if an http row counts as done on resume (RETRY_ERRORS gained "http")."""
    bench.script[("system", "text-tenk-1")] = err("http")
    runner.run([q(1)], bench.path, arms=("system",))
    bench.script.clear()
    counts = runner.run([q(1)], bench.path, arms=("system",))
    assert counts == runner.RunCounts(1, 0, 0)


def builds(bench: Bench) -> list[dict]:
    return sorted((c[2] for c in bench.calls if c[0] == "build"), key=lambda o: sorted(o.items()))


def test_run_builds_the_graphs_once_per_pending_system_arm_with_its_options(bench) -> None:
    """Fails if an arm is built with the wrong options, built twice, or one arm is not built."""
    runner.run([q(1), q(2)], bench.path, arms=runner.ARMS)
    assert builds(bench) == [{}, {"guard": "off"}, {"retrieval": "dense"}]
    assert all(c[1] is None for c in bench.calls if c[0] == "build")


def test_run_gives_each_system_arm_the_graphs_built_with_its_own_options(bench) -> None:
    """Fails if an ablation arm is asked with the plain system graphs."""
    runner.run([q(1)], bench.path, arms=runner.ARMS)
    assert [(c[1], c[2]) for c in bench.asks()] == [
        ("system", bench.graphs),
        ("baseline", None),
        ("system", ("graphs", (("guard", "off"),))),
        ("system", ("graphs", (("retrieval", "dense"),))),
    ]


def test_run_does_not_build_an_arm_with_nothing_pending(bench) -> None:
    """Fails if graphs are built for an arm whose pairs are all done (system_dense here)."""
    seed(bench.path, [row(id="tenk-1", arm="system_dense")])
    runner.run([q(1)], bench.path, arms=runner.ARMS)
    assert builds(bench) == [{}, {"guard": "off"}]


def test_run_builds_only_the_system_graphs_when_no_ablation_pair_is_planned(bench) -> None:
    """Fails if ablation graphs are built although the only question is sql (tenk-only arms)."""
    runner.run([q(1, "sql")], bench.path, arms=runner.ARMS)
    assert builds(bench) == [{}]


# ---- replies.jsonl

LATER = datetime(2026, 11, 26, 10, 16, 0, tzinfo=UTC)
LATEST = datetime(2026, 11, 26, 10, 17, 0, tzinfo=UTC)


def replied(answer: str = "ans") -> arms.ArmResult:
    """An answered ask carrying its whole reply, trace included."""
    reply = response(
        answer=answer,
        citations=[Citation(id="c1", source="rag", ticker="AAPL", text="Cited text 1.")],
        trace=TRACE,
    )
    return arms.ArmResult("answered", "", answer, ("c1",), ("rag",), (), reply)


def replies_of(bench: Bench) -> Path:
    return bench.path.with_name("replies.jsonl")


def no_row(path: Path, values: dict[str, str]) -> None:
    """An append_run that fails, as a full disk would."""
    raise OSError("disk full")


def key(item: dict) -> tuple[str, str, str, str]:
    return (item["id"], item["arm"], item["started_at"], item["code_version"])


def test_run_writes_one_reply_line_per_row_beside_the_runs_file(bench) -> None:
    """Fails if an ask has no line, a line matches another row, or an error gets an answer."""
    bench.script[("system", "text-tenk-1")] = replied("a1")
    bench.script[("baseline", "text-tenk-1")] = err("bad_output")
    bench.script[("system", "text-sql-2")] = replied("a2")
    runner.run([q(1), q(2, "sql")], bench.path, arms=("system", "baseline"))
    rows, lines = runner.read_runs(bench.path), read_replies(replies_of(bench))
    assert [key(line) for line in lines] == [key(r) for r in rows]
    answered = [line for line in lines if line["error"] is None]
    assert [line["reply"]["answer"] for line in answered] == ["a1", "a2"]
    for line, r in zip(lines, rows, strict=True):
        if line["error"] is None:
            assert line["reply"]["latency_ms"] == int(r["latency_ms"])
            assert line["reply"]["citations"][0]["text"] == "Cited text 1."
            assert [s["step"] for s in line["reply"]["trace"]] == list(TRACE_ORDER)
    errored = lines[1]
    assert (errored["arm"], errored["error"], errored["reply"]) == ("baseline", "bad_output", None)


@pytest.mark.parametrize("kind", sorted(runner.RETRY_ERRORS))
def test_run_re_asked_pair_leaves_one_reply_line_matching_its_final_row(
    bench, monkeypatch, kind
) -> None:
    """Fails if the retried pair keeps two lines, or keeps the line of its first, failed ask."""
    bench.script[("system", "text-tenk-1")] = err(kind)
    runner.run([q(1), q(2)], bench.path, arms=("system",))
    monkeypatch.setattr(runner, "_utc_now", lambda: LATER)
    bench.script[("system", "text-tenk-1")] = replied("final")
    runner.run([q(1), q(2)], bench.path, arms=("system",))
    rows = runner.read_runs(bench.path)
    assert [(r["id"], r["error"]) for r in rows] == [
        ("tenk-1", kind),
        ("tenk-2", ""),
        ("tenk-1", ""),
    ]
    lines = [line for line in read_replies(replies_of(bench)) if line["id"] == "tenk-1"]
    assert len(lines) == 1
    assert key(lines[0]) == key(rows[-1])
    assert lines[0]["started_at"] == "2026-11-26T10:16:00Z"
    assert (lines[0]["error"], lines[0]["reply"]["answer"]) == (None, "final")


def test_run_redo_ids_replace_their_reply_line_and_keep_the_others(bench, monkeypatch) -> None:
    """Fails if a redone pair keeps its old line, or the pairs not asked lose theirs."""
    bench.script[("system", "text-tenk-1")] = replied("first")
    bench.script[("system", "text-tenk-2")] = replied("kept")
    runner.run([q(1), q(2)], bench.path, arms=("system",))
    kept = [line for line in read_replies(replies_of(bench)) if line["id"] == "tenk-2"]
    monkeypatch.setattr(runner, "_utc_now", lambda: LATER)
    bench.script[("system", "text-tenk-1")] = replied("again")
    runner.run([q(1), q(2)], bench.path, arms=("system",), redo_ids=frozenset({"tenk-1"}))
    lines = read_replies(replies_of(bench))
    assert [line for line in lines if line["id"] == "tenk-2"] == kept
    assert [line["reply"]["answer"] for line in lines if line["id"] == "tenk-1"] == ["again"]
    assert key(lines[-1]) == key(runner.read_runs(bench.path)[-1])


def test_run_drops_reply_lines_that_match_no_final_row(bench) -> None:
    """Fails if a line for an older or missing row, or a cut-off line, is kept."""
    done = row(started_at="2026-11-26T09:00:00Z", code_version="v0", latency_ms="5")
    seed(bench.path, [done])
    matching = replies.reply_line(done, replied().reply)
    stale = replies.reply_line({**done, "started_at": "2026-11-26T08:00:00Z"}, replied().reply)
    orphan = replies.reply_line({**done, "id": "tenk-7"}, replied().reply)
    replies_of(bench).write_text(
        stale + matching + orphan + '{"id": "tenk-', encoding="utf-8", newline="\n"
    )
    runner.run([q(1), q(2)], bench.path, arms=("system",))
    lines = read_replies(replies_of(bench))
    assert [key(line) for line in lines] == [key(r) for r in runner.read_runs(bench.path)]
    assert replies_of(bench).read_text(encoding="utf-8").startswith(matching)


def test_run_writes_the_reply_line_before_its_row(bench, monkeypatch) -> None:
    """Fails if the row is written first, so a stop between the two leaves a row without reply."""
    monkeypatch.setattr(runner, "append_run", no_row)
    with pytest.raises(OSError):
        runner.run([q(1)], bench.path, arms=("system",))
    assert [line["id"] for line in read_replies(replies_of(bench))] == ["tenk-1"]
    assert not bench.path.exists()


def test_run_redo_keeps_the_earlier_reply_line_until_its_new_row_is_written(
    bench, monkeypatch
) -> None:
    """Fails if a redone pair's earlier line goes before its new row is in, so a stop between
    the two leaves the pair's last row without its line, or a later run keeps two lines."""
    bench.script[("system", "text-tenk-1")] = replied("first")
    runner.run([q(1)], bench.path, arms=("system",))
    redo = frozenset({"tenk-1"})
    bench.script[("system", "text-tenk-1")] = replied("again")
    with monkeypatch.context() as patch:
        patch.setattr(runner, "_utc_now", lambda: LATER)
        patch.setattr(runner, "append_run", no_row)
        with pytest.raises(OSError):
            runner.run([q(1)], bench.path, arms=("system",), redo_ids=redo)
    (done,) = runner.read_runs(bench.path)
    matching = [line for line in read_replies(replies_of(bench)) if key(line) == key(done)]
    assert [line["reply"]["answer"] for line in matching] == ["first"]
    monkeypatch.setattr(runner, "_utc_now", lambda: LATEST)
    bench.script[("system", "text-tenk-1")] = replied("final")
    runner.run([q(1)], bench.path, arms=("system",), redo_ids=redo)
    rows, lines = runner.read_runs(bench.path), read_replies(replies_of(bench))
    assert [key(line) for line in lines] == [key(rows[-1])]
    assert lines[0]["reply"]["answer"] == "final"


def test_run_writes_the_same_reply_bytes_for_the_same_asks(bench, tmp_path) -> None:
    """Fails if the line or key order depends on anything but the asks, or lines end in CRLF."""
    bench.script[("system", "text-tenk-1")] = replied("5 € — Ü\nnext")
    other = tmp_path / "other" / "runs.csv"
    runner.run([q(1)], bench.path, arms=("system",))
    runner.run([q(1)], other, arms=("system",))
    data = replies_of(bench).read_bytes()
    assert data == other.with_name("replies.jsonl").read_bytes()
    assert b"\r" not in data
    assert "5 € — Ü".encode() in data
    assert list(read_replies(replies_of(bench))[0]) == LINE_KEYS
