"""Runs the benchmark questions through each arm and keeps an append-only log of the answers."""

import csv
import os
import subprocess
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import rag_engine.api as rag_api
from evaluation.core import arms, replies
from evaluation.core.questions import Question
from orchestrator import graph, llm

RUN_COLUMNS = (
    "id",
    "kind",
    "arm",
    "outcome",
    "error",
    "answer",
    "cited_ids",
    "route",
    "warnings",
    "latency_ms",
    "backoff_429_ms",
    "llm_attempts",
    "rate_limited_attempts",
    "llm",
    "started_at",
    "code_version",
)
ARMS = ("system", "baseline", "system_guard_off", "system_dense")
SYSTEM_ARMS: dict[str, dict[str, str]] = {
    "system": {},
    "system_guard_off": {"guard": "off"},
    "system_dense": {"retrieval": "dense"},
}
BASELINE_KINDS = frozenset({"tenk", "two_source"})
TENK_ONLY_ARMS = frozenset({"system_guard_off", "system_dense"})
RETRY_ERRORS = frozenset({"rate_limited", "timeout", "http"})
MAX_SERVICE_FAILURES_IN_ROW = 3
# At least 60/40 s for the 40 requests/minute free-tier limit reported for the NVIDIA build
# API, doubled so other work can share the key.
DEFAULT_DELAY_S = 3.0
WARM_UP_QUERY = "total net sales"
LIST_SEPARATOR = ";"
# Only a guard against a hung git: the lookup usually takes well under a second, but it took over
# 10 s on a busy machine and the run then recorded "unknown".
GIT_TIMEOUT_S = 60
UNKNOWN_VERSION = "unknown"
DIRTY_SUFFIX = "-dirty"
# Code that decides what a benchmark row measured; the benchmark's own files (runs.csv, results,
# charts) are left out, so appending a row never marks the next one dirty.
PRODUCT_PATHS = ("orchestrator", "rag_engine", "atlas_kv", "rdl_engine", "evaluation/core/*.py")
STARTED_AT_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
REPO_ROOT = Path(__file__).resolve().parents[2]
MS_PER_S = 1000
RUNS_BAD_HEADER = "The runs file has unexpected columns; move it aside or use another folder."
RUNS_NOT_UTF8 = "The runs file is not UTF-8 text; move it aside or use another --out-dir."
RATE_LIMIT_STORM = "The model service keeps refusing requests; try again later."

_sleep = time.sleep
_monotonic = time.monotonic
_perf_counter = time.perf_counter


def _utc_now() -> datetime:
    return datetime.now(UTC)


class Pacer:
    """Keeps at least delay_s between the starts of consecutive model attempts."""

    def __init__(self, delay_s: float, clock: Callable[[], float], sleep: Callable[[float], None]):
        self._delay_s = delay_s
        self._clock = clock
        self._sleep = sleep
        self._last: float | None = None

    def wait(self) -> float:
        """Sleep as long as the delay still requires; return the seconds asked to sleep."""
        asked = 0.0
        if self._last is not None:
            asked = max(0.0, self._delay_s - (self._clock() - self._last))
            self._sleep(asked)
        self._last = self._clock()
        return asked


@dataclass(frozen=True)
class CallStats:
    """Model-call figures of one question: attempts, 429 replies, pacing and backoff seconds."""

    attempts: int
    rate_limited: int
    paced_s: float
    backoff_429_s: float


class _Recorder:
    """Counts model attempts while the hooks are active."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        """Start counting from zero."""
        self._attempts = 0
        self._rate_limited = 0
        self._paced_s = 0.0
        self._backoff_s = 0.0
        self._last_429 = False

    def snapshot(self) -> CallStats:
        """The counts so far, as a new object."""
        return CallStats(self._attempts, self._rate_limited, self._paced_s, self._backoff_s)

    def wrap_attempt(self, original: Callable, pacer: Pacer) -> Callable:
        """An attempt function that paces, counts and notes whether the reply was a 429."""

        def attempt(endpoint, body):
            self._paced_s += pacer.wait()
            self._attempts += 1
            self._last_429 = False
            status, data = original(endpoint, body)
            self._last_429 = status == llm.HTTP_TOO_MANY_REQUESTS
            self._rate_limited += int(self._last_429)
            return status, data

        return attempt

    def wrap_sleep(self, original: Callable) -> Callable:
        """A sleep function that adds the wait to the backoff total after a 429."""

        def sleep(seconds):
            if self._last_429:
                self._backoff_s += seconds
            original(seconds)

        return sleep


@contextmanager
def llm_hooks(pacer: Pacer) -> Iterator[_Recorder]:
    """Pace and count the model attempts made inside the block."""
    recorder = _Recorder()
    original_attempt, original_sleep = llm._attempt, llm._sleep
    llm._attempt = recorder.wrap_attempt(original_attempt, pacer)
    llm._sleep = recorder.wrap_sleep(original_sleep)
    try:
        yield recorder
    finally:
        llm._attempt, llm._sleep = original_attempt, original_sleep


def _git(root: Path, *args: str) -> str:
    """The output of one git command run in root; a failure or timeout raises."""
    done = subprocess.run(
        ["git", *args],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=GIT_TIMEOUT_S,
        check=True,
    )
    return done.stdout.strip()


def code_version(root: Path = REPO_ROOT) -> str:
    """The short git commit of root, with "-dirty" when product code differs; else "unknown"."""
    try:
        sha = _git(root, "rev-parse", "--short", "HEAD")
        changed = _git(root, "diff", "--name-only", "HEAD", "--", *PRODUCT_PATHS)
        added = _git(root, "ls-files", "--others", "--exclude-standard", "--", *PRODUCT_PATHS)
    except (OSError, subprocess.SubprocessError):
        return UNKNOWN_VERSION
    if not sha:
        return UNKNOWN_VERSION
    return sha + DIRTY_SUFFIX if changed or added else sha


def llm_label(dry_run: bool) -> str:
    """Name of the models behind a run: "stub" or "fast|strong"."""
    if dry_run:
        return "stub"
    fast = os.environ.get("SF_LLM_FAST_MODEL", "").strip() or llm.DEFAULT_MODELS["fast"]
    strong = os.environ.get("SF_LLM_STRONG_MODEL", "").strip() or llm.DEFAULT_MODELS["strong"]
    return f"{fast}|{strong}"


def read_runs(path: Path) -> list[dict[str, str]]:
    """The rows of the run log; a truncated last line is skipped."""
    if not path.exists() or path.stat().st_size == 0:
        return []
    try:
        with path.open(encoding="utf-8", newline="") as handle:
            rows = list(csv.reader(handle))
    except UnicodeDecodeError as error:
        raise ValueError(RUNS_NOT_UTF8) from error
    if tuple(rows[0]) != RUN_COLUMNS:
        raise ValueError(RUNS_BAD_HEADER)
    return [
        dict(zip(RUN_COLUMNS, row, strict=True)) for row in rows[1:] if len(row) == len(RUN_COLUMNS)
    ]


def append_run(path: Path, row: Mapping[str, str]) -> None:
    """Add one row to the run log, writing the header first for a new file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = not path.exists() or path.stat().st_size == 0
    needs_break = False
    if not fresh:
        with path.open("rb") as handle:
            handle.seek(-1, os.SEEK_END)
            needs_break = handle.read(1) != b"\n"
    with path.open("a", encoding="utf-8", newline="") as handle:
        if needs_break:
            handle.write("\n")
        writer = csv.writer(handle, lineterminator="\n")
        if fresh:
            writer.writerow(RUN_COLUMNS)
        writer.writerow([row[column] for column in RUN_COLUMNS])


def _planned(questions: Sequence[Question], arm_names: Sequence[str]) -> list[tuple[Question, str]]:
    """Every (question, arm) pair the selection covers, in question order, arms in ARMS order."""
    return [
        (question, arm)
        for question in questions
        for arm in ARMS
        if arm in arm_names and arm_covers(arm, question.kind)
    ]


def arm_covers(arm: str, kind: str) -> bool:
    """Whether an arm is planned for a question kind."""
    if arm == "system":
        return True
    if arm == "baseline":
        return kind in BASELINE_KINDS
    if arm in TENK_ONLY_ARMS:
        return kind == "tenk"
    return False


def pending(
    questions: Sequence[Question],
    runs: Sequence[Mapping[str, str]],
    arm_names: Sequence[str],
    redo_ids: frozenset[str] | set[str],
) -> list[tuple[Question, str]]:
    """The (question, arm) pairs still to ask, in question order, arms in ARMS order."""
    last = {(r["id"], r["arm"]): r for r in runs}
    todo = []
    for question, arm in _planned(questions, arm_names):
        row = last.get((question.id, arm))
        done = row is not None and row["error"] not in RETRY_ERRORS
        if not done or question.id in redo_ids:
            todo.append((question, arm))
    return todo


@dataclass(frozen=True)
class RunCounts:
    """How many asks were made, how many were already done, and how many ended in an error."""

    asked: int
    skipped: int
    errors: int


def _ask(arm: str, graphs_by_arm: Mapping[str, object], question: Question) -> arms.ArmResult:
    """Ask one arm with a fresh deadline."""
    deadline = _monotonic() + arms.ASK_DEADLINE_S
    if arm in SYSTEM_ARMS:
        return arms.ask_system(graphs_by_arm[arm], question.question, deadline)
    return arms.ask_baseline(question.question, deadline)


def _row(
    question: Question,
    arm: str,
    result: arms.ArmResult,
    stats: CallStats,
    elapsed: float,
    meta: tuple[str, str, str],
) -> dict[str, str]:
    """One run-log row; latency leaves out the harness's own pacing waits."""
    return {
        "id": question.id,
        "kind": question.kind,
        "arm": arm,
        "outcome": result.outcome,
        "error": result.error,
        "answer": result.answer,
        "cited_ids": LIST_SEPARATOR.join(result.cited_ids),
        "route": LIST_SEPARATOR.join(result.route),
        "warnings": LIST_SEPARATOR.join(result.warnings),
        "latency_ms": str(max(0, round((elapsed - stats.paced_s) * MS_PER_S))),
        "backoff_429_ms": str(round(stats.backoff_429_s * MS_PER_S)),
        "llm_attempts": str(stats.attempts),
        "rate_limited_attempts": str(stats.rate_limited),
        "llm": meta[0],
        "started_at": meta[1],
        "code_version": meta[2],
    }


def run(
    questions: Sequence[Question],
    runs_path: Path,
    *,
    arms: Sequence[str] = ARMS,
    delay_s: float = DEFAULT_DELAY_S,
    redo_ids: frozenset[str] | set[str] = frozenset(),
    llm_label: str = "stub",
) -> RunCounts:
    """Ask every pending (question, arm) pair; append one row and one reply line per answer.

    The reply line goes first and a re-asked pair's earlier line goes only once the new row is
    in, so a stop between the writes leaves a line that matches no last row (dropped by the sync
    of the next run that asks), never a last row without its line.
    """
    runs = read_runs(runs_path)
    todo = pending(questions, runs, arms, redo_ids)
    skipped = len(_planned(questions, arms)) - len(todo)
    if not todo:
        return RunCounts(0, skipped, 0)
    replies_file = replies.replies_path(runs_path)
    replied_pairs = replies.sync(replies_file, runs)
    graphs = {
        arm: graph.build_graphs(None, **SYSTEM_ARMS[arm])
        for arm in SYSTEM_ARMS
        if any(a == arm for _, a in todo)
    }
    rag_api.search(WARM_UP_QUERY, None, 1)
    errors = storm = 0
    with llm_hooks(Pacer(delay_s, _monotonic, _sleep)) as recorder:
        for question, arm in todo:
            recorder.reset()
            version = code_version()
            meta = (llm_label, _utc_now().strftime(STARTED_AT_FORMAT), version)
            started = _perf_counter()
            result = _ask(arm, graphs, question)
            elapsed = _perf_counter() - started
            row = _row(question, arm, result, recorder.snapshot(), elapsed, meta)
            replies.write_reply(replies_file, row, result.reply)
            append_run(runs_path, row)
            if (question.id, arm) in replied_pairs:
                replies.drop_earlier(replies_file, (question.id, arm))
            errors += bool(result.error)
            storm = storm + 1 if result.error in RETRY_ERRORS else 0
            if storm >= MAX_SERVICE_FAILURES_IN_ROW:
                raise llm.LLMError("rate_limited", RATE_LIMIT_STORM)
    return RunCounts(len(todo), skipped, errors)
