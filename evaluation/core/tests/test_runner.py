"""Offline tests for the benchmark runner: pacing, call hooks, the runs file and the run loop."""

import csv
import subprocess
from collections import deque
from dataclasses import FrozenInstanceError, dataclass, field
from pathlib import Path

import httpx
import pytest

import database.queries
import orchestrator.graph
import rag_engine.api
import rag_engine.store as store
from evaluation.core import arms, runner
from evaluation.core.questions import Question
from orchestrator import llm

REPO_ROOT = Path(__file__).resolve().parents[3]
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


# ---- constants


def test_constants_follow_the_spec() -> None:
    """Fails if a constant differs from the spec."""
    assert runner.RUN_COLUMNS == (
        "id", "kind", "arm", "outcome", "error", "answer", "cited_ids", "route", "warnings",
        "latency_ms", "backoff_429_ms", "llm_attempts", "rate_limited_attempts", "llm",
        "code_version",
    )  # fmt: skip
    assert runner.ARMS == ("system", "baseline")
    assert runner.RETRY_ERRORS == frozenset({"rate_limited", "timeout"})
    assert runner.MAX_RATE_LIMITED_IN_ROW == 3
    assert runner.DEFAULT_DELAY_S == 3.0
    assert runner.WARM_UP_QUERY == "total net sales"


def test_run_counts_and_call_stats_are_frozen() -> None:
    """Fails if either record can be changed."""
    counts = runner.RunCounts(asked=1, skipped=2, errors=3)
    with pytest.raises(FrozenInstanceError):
        counts.asked = 5  # type: ignore[misc]
    stats = runner.CallStats(attempts=1, rate_limited=0, paced_s=0.0, backoff_429_s=0.0)
    with pytest.raises(FrozenInstanceError):
        stats.attempts = 5  # type: ignore[misc]


# ---- Pacer


class PacerClock:
    def __init__(self) -> None:
        self.now = 10.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def test_pacer_first_wait_returns_zero_without_sleeping() -> None:
    """Fails if the first wait sleeps."""
    clock = PacerClock()
    assert runner.Pacer(3.0, clock, clock.sleep).wait() == 0.0
    assert clock.slept == []


def test_pacer_sleeps_the_rest_of_the_delay_measured_from_the_previous_return() -> None:
    """Fails if the delay is measured from a wait's start, or the sleep is not returned."""
    clock = PacerClock()
    pacer = runner.Pacer(3.0, clock, clock.sleep)
    pacer.wait()  # returns at 10.0
    clock.now = 11.0
    assert pacer.wait() == 2.0  # sleeps to 13.0
    assert clock.now == 13.0
    clock.now = 14.0
    assert pacer.wait() == 2.0  # 3.0 after the return at 13.0, not after 11.0
    assert clock.slept == [2.0, 2.0]


def test_pacer_does_not_sleep_when_the_delay_has_passed() -> None:
    """Fails if a negative or full delay is slept."""
    clock = PacerClock()
    pacer = runner.Pacer(3.0, clock, clock.sleep)
    pacer.wait()
    clock.now = 20.0
    assert pacer.wait() == 0.0
    assert all(seconds == 0 for seconds in clock.slept)


# ---- llm_hooks through the real retry path


class FakePacer:
    def __init__(self, waits: list[float], events: list[str]) -> None:
        self.waits = deque(waits)
        self.events = events
        self.calls = 0

    def wait(self) -> float:
        self.calls += 1
        self.events.append("wait")
        return self.waits.popleft()


@dataclass
class Http:
    statuses: deque = field(default_factory=deque)
    events: list[str] = field(default_factory=list)
    slept: list[float] = field(default_factory=list)


@pytest.fixture
def http(monkeypatch: pytest.MonkeyPatch) -> Http:
    """The nvidia provider over a mock transport; replies come from `statuses`."""
    state = Http()
    monkeypatch.setenv("SF_LLM_PROVIDER", "nvidia")
    monkeypatch.setenv("NVIDIA_API_KEY", "nv" + "api-test")

    def handler(request: httpx.Request) -> httpx.Response:
        state.events.append("http")
        item = state.statuses.popleft()
        if isinstance(item, Exception):
            raise item
        if item == 200:
            return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})
        return httpx.Response(item)

    def record_sleep(seconds: float) -> None:
        state.events.append("sleep")
        state.slept.append(seconds)

    monkeypatch.setattr(llm, "_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(llm, "_sleep", record_sleep)
    return state


def ask_llm() -> str:
    return llm.complete_text("system", "user", tier="fast")


def test_hooks_count_a_429_and_its_backoff_and_pace_before_each_attempt(http) -> None:
    """Fails if the wait is not before each attempt, or the 429 backoff is not counted."""
    http.statuses.extend([429, 200])
    pacer = FakePacer([0.5, 0.25], http.events)
    with runner.llm_hooks(pacer) as recorder:
        assert ask_llm() == "ok"
        stats = recorder.snapshot()
    assert stats == runner.CallStats(attempts=2, rate_limited=1, paced_s=0.75, backoff_429_s=1.0)
    assert http.events == ["wait", "http", "sleep", "wait", "http"]
    assert http.slept == [1.0]  # the original sleep still runs


def test_hooks_do_not_count_the_backoff_after_a_500(http) -> None:
    """Fails if a backoff after a 5xx is counted as 429 backoff."""
    http.statuses.extend([500, 200])
    with runner.llm_hooks(FakePacer([0.0, 0.0], http.events)) as recorder:
        ask_llm()
        stats = recorder.snapshot()
    assert (stats.attempts, stats.rate_limited, stats.backoff_429_s) == (2, 0, 0.0)
    assert http.slept == [1.0]


def test_hooks_count_only_the_backoff_that_follows_a_429(http) -> None:
    """Fails if the 4.0 s backoff after a 500 is added to the 429 backoff."""
    http.statuses.extend([429, 500, 200])
    with runner.llm_hooks(FakePacer([0.0] * 3, http.events)) as recorder:
        ask_llm()
        stats = recorder.snapshot()
    assert (stats.attempts, stats.rate_limited, stats.backoff_429_s) == (3, 1, 1.0)
    assert http.slept == [1.0, 4.0]


def test_hooks_treat_an_attempt_that_raises_as_not_429(http) -> None:
    """Fails if a timeout after a 429 still counts its backoff as 429 backoff."""
    http.statuses.extend([429, httpx.ReadTimeout("slow"), 200])
    with runner.llm_hooks(FakePacer([0.0] * 3, http.events)) as recorder:
        ask_llm()
        stats = recorder.snapshot()
    assert (stats.attempts, stats.rate_limited, stats.backoff_429_s) == (3, 1, 1.0)


def test_hooks_count_every_attempt_when_all_are_429_and_the_error_propagates(http) -> None:
    """Fails if the final error is lost or the counts stop early."""
    http.statuses.extend([429, 429, 429])
    with runner.llm_hooks(FakePacer([0.0] * 3, http.events)) as recorder:
        with pytest.raises(llm.LLMError) as caught:
            ask_llm()
        stats = recorder.snapshot()
    assert caught.value.kind == "rate_limited"
    assert (stats.attempts, stats.rate_limited, stats.backoff_429_s) == (3, 3, 5.0)


def test_hooks_reset_clears_the_counts(http) -> None:
    """Fails if reset keeps old counts or stops counting."""
    http.statuses.extend([200, 429, 200])
    with runner.llm_hooks(FakePacer([0.5] * 3, http.events)) as recorder:
        ask_llm()
        recorder.reset()
        assert recorder.snapshot() == runner.CallStats(
            attempts=0, rate_limited=0, paced_s=0.0, backoff_429_s=0.0
        )
        ask_llm()
        stats = recorder.snapshot()
    assert (stats.attempts, stats.rate_limited, stats.paced_s) == (2, 1, 1.0)


def test_hooks_restore_attempt_and_sleep_on_exit_and_after_an_exception(http) -> None:
    """Fails if either function stays wrapped after the block, also after an error."""
    original = (llm._attempt, llm._sleep)
    with runner.llm_hooks(FakePacer([], [])):
        assert llm._attempt is not original[0]
        assert llm._sleep is not original[1]
    assert (llm._attempt, llm._sleep) == original
    with pytest.raises(RuntimeError), runner.llm_hooks(FakePacer([], [])):
        raise RuntimeError("boom")
    assert (llm._attempt, llm._sleep) == original


def test_hooks_ignore_stub_calls(monkeypatch) -> None:
    """Fails if a stub call is paced or counted."""
    monkeypatch.setenv("SF_LLM_PROVIDER", "stub")
    monkeypatch.setattr(llm, "stub", llm.StubLLM(["reply"]))
    pacer = FakePacer([], [])
    with runner.llm_hooks(pacer) as recorder:
        assert ask_llm() == "reply"
        stats = recorder.snapshot()
    assert pacer.calls == 0
    assert stats == runner.CallStats(attempts=0, rate_limited=0, paced_s=0.0, backoff_429_s=0.0)


# ---- code_version and llm_label


def fake_git(monkeypatch, *, stdout="abc1234\n", returncode=0, raises=None) -> list:
    seen: list[tuple] = []

    def fake(args, **kwargs):
        seen.append((args, kwargs))
        if raises:
            raise raises
        if returncode and kwargs.get("check"):
            raise subprocess.CalledProcessError(returncode, args)
        text = kwargs.get("text") or kwargs.get("universal_newlines") or kwargs.get("encoding")
        out = stdout if text else stdout.encode()
        return subprocess.CompletedProcess(args, returncode, stdout=out, stderr=out[:0])

    monkeypatch.setattr(subprocess, "run", fake)
    return seen


def test_code_version_reads_the_short_head_in_the_repository_root(monkeypatch) -> None:
    """Fails if the command, folder or time limit differ, or the newline is kept."""
    seen = fake_git(monkeypatch)
    assert runner.code_version() == "abc1234"
    args, kwargs = seen[0]
    assert list(args) == ["git", "rev-parse", "--short", "HEAD"]
    assert Path(kwargs["cwd"]).resolve() == REPO_ROOT
    assert kwargs["timeout"] == 10


@pytest.mark.parametrize(
    "failure",
    [
        {"raises": FileNotFoundError("git")},
        {"raises": subprocess.TimeoutExpired("git", 10)},
        {"raises": OSError("denied")},
        {"returncode": 128, "stdout": "fatal\n"},
    ],
)
def test_code_version_is_unknown_on_any_failure(monkeypatch, failure) -> None:
    """Fails if a git failure raises or leaks output."""
    fake_git(monkeypatch, **failure)
    assert runner.code_version() == "unknown"


def test_llm_label_is_stub_for_a_dry_run_whatever_the_env(monkeypatch) -> None:
    """Fails if a dry run names real models."""
    monkeypatch.setenv("SF_LLM_FAST_MODEL", "fast-x")
    assert runner.llm_label(True) == "stub"


def test_llm_label_strips_the_env_models(monkeypatch) -> None:
    """Fails if the env values are not stripped or the order is wrong."""
    monkeypatch.setenv("SF_LLM_FAST_MODEL", "  fast-x ")
    monkeypatch.setenv("SF_LLM_STRONG_MODEL", "strong-y\n")
    assert runner.llm_label(False) == "fast-x|strong-y"


@pytest.mark.parametrize("value", [None, "   "])
def test_llm_label_falls_back_to_the_default_models(monkeypatch, value) -> None:
    """Fails if an unset or blank variable is not replaced by the default."""
    for name in ("SF_LLM_FAST_MODEL", "SF_LLM_STRONG_MODEL"):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    expected = f"{llm.DEFAULT_MODELS['fast']}|{llm.DEFAULT_MODELS['strong']}"
    assert runner.llm_label(False) == expected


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
    pairs = runner.pending(QUESTIONS, [], runner.ARMS, frozenset())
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


@pytest.mark.parametrize("error", ["", "http", "bad_output"])
def test_pending_treats_a_row_without_a_retryable_error_as_done(error) -> None:
    """Fails if an answered or permanently failed pair is asked again."""
    runs = [row(id="tenk-1", arm="system", error=error)]
    pairs = runner.pending([q(1)], runs, ("system",), frozenset())
    assert pairs == []


@pytest.mark.parametrize("error", ["rate_limited", "timeout"])
def test_pending_asks_a_retryable_error_again(error) -> None:
    """Fails if a rate_limited or timeout row counts as done."""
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
    assert keys(runner.pending([q(1)], runs, runner.ARMS, frozenset())) == [("tenk-1", "baseline")]


def test_pending_asks_redo_ids_again_on_every_arm_and_only_those() -> None:
    """Fails if a redo id is skipped, or another id is redone."""
    runs = [row(id=f"tenk-{n}", arm=arm) for n in (1, 3) for arm in runner.ARMS]
    pairs = runner.pending([q(1), q(3)], runs, runner.ARMS, frozenset({"tenk-3"}))
    assert keys(pairs) == [("tenk-3", "system"), ("tenk-3", "baseline")]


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

    def build_graphs(checkpointer):
        b.calls.append(("build", checkpointer))
        return b.graphs

    def search(*args, **kwargs):
        b.calls.append(("search", args, kwargs))
        b.clock.perf += 50.0  # the warm-up is slow and must not show in any latency

    def version() -> str:
        b.calls.append(("code_version",))
        return "v1"

    def attempt(endpoint, body):
        return (b.statuses.popleft() if b.statuses else 200), b""

    monkeypatch.setattr(runner, "code_version", version)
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
    counts = runner.run([q(1)], bench.path)
    assert counts == runner.RunCounts(0, 2, 0)
    assert bench.calls == []


def test_run_counts_skipped_pairs_and_asks_only_the_rest(bench) -> None:
    """Fails if done pairs are asked again or not counted as skipped."""
    seed(
        bench.path,
        [row(id="tenk-1", arm="system"), row(id="tenk-1", arm="baseline"), row(id="tenk-2")],
    )
    counts = runner.run([q(1), q(2)], bench.path)
    assert counts == runner.RunCounts(1, 3, 0)
    assert [(c[1], c[3]) for c in bench.asks()] == [("baseline", "text-tenk-2")]


def test_run_warms_up_once_reads_the_version_once_and_builds_graphs_once(bench) -> None:
    """Fails if the warm-up, version or graph build repeats or is taken from the wrong arguments."""
    runner.run([q(1), q(2)], bench.path, arms=("system",))
    assert bench.names().count("search") == 1
    assert bench.names().count("code_version") == 1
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
    runner.run([q(1, "sql"), q(2, "anomaly")], bench.path)
    assert bench.asks("baseline") == []
    assert [c[3] for c in bench.asks("system")] == ["text-sql-1", "text-anomaly-2"]


def test_run_asks_in_order_and_appends_each_row_once(bench) -> None:
    """Fails if the order differs or a row is appended twice."""
    counts = runner.run([q(1), q(2, "sql")], bench.path)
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
        "code_version": "v1",
    }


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
        ["rate_limited", "timeout", "rate_limited", "rate_limited"],
        ["rate_limited", "rate_limited", "http", "rate_limited", "rate_limited"],
    ],
)
def test_run_raises_no_storm_when_the_rate_limited_rows_are_not_consecutive(bench, kinds) -> None:
    """Fails if rate_limited rows are counted without a break in between."""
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
