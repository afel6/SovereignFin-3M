"""Offline tests for the benchmark runner: pacing, call hooks, code version and model label."""

import subprocess
from collections import deque
from dataclasses import FrozenInstanceError, dataclass, field
from pathlib import Path

import httpx
import pytest

from evaluation.core import runner
from orchestrator import llm

REPO_ROOT = Path(__file__).resolve().parents[3]

# ---- constants


def test_constants_follow_the_spec() -> None:
    """Fails if a constant differs from the spec."""
    assert runner.RUN_COLUMNS == (
        "id", "kind", "arm", "outcome", "error", "answer", "cited_ids", "route", "warnings",
        "latency_ms", "backoff_429_ms", "llm_attempts", "rate_limited_attempts", "llm",
        "started_at", "code_version",
    )  # fmt: skip
    assert runner.ARMS == ("system", "baseline", "system_guard_off", "system_dense")
    assert runner.SYSTEM_ARMS == {
        "system": {},
        "system_guard_off": {"guard": "off"},
        "system_dense": {"retrieval": "dense"},
    }
    assert runner.RETRY_ERRORS == frozenset({"rate_limited", "timeout", "http"})
    assert runner.MAX_SERVICE_FAILURES_IN_ROW == 3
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
        out = (stdout if args[1] == "rev-parse" else "") if text else stdout.encode()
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
    assert kwargs["timeout"] == 60
    assert all(Path(kw["cwd"]).resolve() == REPO_ROOT and kw["timeout"] == 60 for _, kw in seen)


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A one-commit repository holding orchestrator/a.py and docs/n.txt."""
    root = tmp_path / "repo"
    (root / "orchestrator").mkdir(parents=True)
    (root / "docs").mkdir()
    (root / "orchestrator" / "a.py").write_bytes(b"x = 1\n")
    (root / "docs" / "n.txt").write_bytes(b"note\n")
    git(root, "init", "-q")
    git(root, "config", "user.email", "t@example.invalid")
    git(root, "config", "user.name", "t")
    git(root, "config", "core.autocrlf", "true")
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "first")
    return root


def head(root: Path) -> str:
    done = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )
    return done.stdout.strip()


def test_code_version_of_a_clean_repository_is_the_short_sha(repo) -> None:
    """Fails if a clean tree reads dirty or the sha is not the short HEAD."""
    assert runner.code_version(repo) == head(repo)
    assert "-" not in runner.code_version(repo)


def test_code_version_marks_a_tracked_edit_under_a_product_path_dirty(repo) -> None:
    """Fails if a tracked edit in a product folder is not marked."""
    (repo / "orchestrator" / "a.py").write_bytes(b"x = 2\n")
    assert runner.code_version(repo) == f"{head(repo)}-dirty"


def test_code_version_marks_an_untracked_file_under_a_product_path_dirty(repo) -> None:
    """Fails if only the tracked diff is checked."""
    (repo / "orchestrator" / "new.py").write_bytes(b"y = 1\n")
    assert runner.code_version(repo) == f"{head(repo)}-dirty"


def test_code_version_ignores_edits_outside_the_product_paths(repo) -> None:
    """Fails if any change in the repository marks the version dirty."""
    (repo / "docs" / "n.txt").write_bytes(b"other\n")
    (repo / "docs" / "new.txt").write_bytes(b"new\n")
    assert runner.code_version(repo) == head(repo)


def test_code_version_reads_a_line_ending_only_change_clean(repo) -> None:
    """Fails if the dirty check uses git status, which lists a CRLF-only rewrite as modified."""
    (repo / "orchestrator" / "a.py").write_bytes(b"x = 1\r\n")
    assert runner.code_version(repo) == head(repo)


def test_code_version_is_unknown_when_only_the_dirty_check_fails(monkeypatch, repo) -> None:
    """Fails if an unreadable diff is read as a clean tree."""
    real = subprocess.run

    def run(args, **kwargs):
        if args[1] == "diff":
            raise subprocess.TimeoutExpired(args, 1)
        return real(args, **kwargs)

    monkeypatch.setattr(subprocess, "run", run)
    assert runner.code_version(repo) == "unknown"


def test_code_version_ignores_the_benchmark_files_it_writes(repo) -> None:
    """Fails if appending a row to a tracked runs.csv marks the next row dirty."""
    core = repo / "evaluation" / "core"
    core.mkdir(parents=True)
    (core / "runner.py").write_bytes(b"x = 1\n")
    (core / "runs.csv").write_bytes(b"id\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "benchmark")
    (core / "runs.csv").write_bytes(b"id\nq1\n")
    (core / "results.md").write_bytes(b"# results\n")
    (core / "replies.jsonl").write_bytes(b"{}\n")
    assert runner.code_version(repo) == head(repo)
    (core / "runner.py").write_bytes(b"x = 2\n")
    assert runner.code_version(repo) == f"{head(repo)}-dirty"


def test_code_version_of_a_folder_that_is_not_a_repository_is_unknown(tmp_path) -> None:
    """Fails if a non-repository gives a sha or raises."""
    plain = tmp_path / "plain"
    plain.mkdir()
    assert runner.code_version(plain) == "unknown"


def test_code_version_still_reads_a_head_that_git_reports_slowly_under_load(monkeypatch) -> None:
    """Fails if a git that needs 30 s on a busy machine (seen: over 10 s) gives "unknown"."""
    slow_git_s = 30

    def slow(args, **kwargs):
        if kwargs["timeout"] < slow_git_s:
            raise subprocess.TimeoutExpired(args, kwargs["timeout"])
        out = "abc1234\n" if args[1] == "rev-parse" else ""
        return subprocess.CompletedProcess(args, 0, stdout=out, stderr="")

    monkeypatch.setattr(subprocess, "run", slow)
    assert runner.code_version() == "abc1234"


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
