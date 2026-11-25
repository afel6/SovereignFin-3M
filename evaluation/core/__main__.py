"""Command line for the core benchmark: sample questions, run both arms, write the report."""

from __future__ import annotations

import argparse
import contextlib
import errno
import math
import os
import sys
import tempfile
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_QUESTIONS = REPO_ROOT / "evaluation" / "core" / "questions.csv"
DEFAULT_OUT_DIR = REPO_ROOT / "evaluation" / "core"
DEFAULT_CLEANED = REPO_ROOT / "data" / "processed" / "cleaned_10k_reports.parquet"
DEFAULT_SPLITS = REPO_ROOT / "evaluation" / "splits.csv"
DRY_RUN_DIR_NAME = "sovereignfin-core-dry-run"
PROVIDER_ENV = "SF_LLM_PROVIDER"
STUB_PROVIDER = "stub"
ARM_CHOICES = ("both", "system", "baseline")
RUNS_FILE = "runs.csv"
RESULTS_FILE = "results.md"
UNKNOWN_IDS = "Some --ids are not in the questions file: {ids}."
BAD_LIMIT = "--limit must be 1 or more."
BAD_DELAY = "--delay must be 0 or more."
FILE_FAILED = "A file could not be read or written: {name}."
UNKNOWN_FILE = "unknown"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m evaluation.core", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sample = sub.add_parser("sample", help="sample the question set")
    sample.add_argument("--cleaned", type=Path, default=DEFAULT_CLEANED)
    sample.add_argument("--splits", type=Path, default=DEFAULT_SPLITS)
    sample.add_argument("--out", type=Path, default=DEFAULT_QUESTIONS)
    run = sub.add_parser("run", help="ask the questions and write the report")
    run.add_argument("--questions", type=Path, default=DEFAULT_QUESTIONS)
    run.add_argument("--out-dir", type=Path, default=None)
    run.add_argument("--limit", type=int, default=None)
    run.add_argument("--delay", type=float, default=None, help="seconds between model calls")
    run.add_argument("--dry-run", action="store_true", help="use the offline stub model")
    run.add_argument("--ids", default=None, help="comma-separated question ids to ask again")
    run.add_argument("--arm", choices=ARM_CHOICES, default="both")
    report = sub.add_parser("report", help="rebuild the report from runs.csv")
    report.add_argument("--questions", type=Path, default=DEFAULT_QUESTIONS)
    report.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    return parser


def _read_table(reader: Callable[[Path], Any], path: Path) -> Any:
    """Read a table file; a missing file names its own path in the error."""
    if not path.is_file():
        raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), str(path))
    return reader(path)


def _sample(args: argparse.Namespace) -> str:
    import pandas as pd

    from evaluation.core import db_gold, questions

    cleaned = _read_table(pd.read_parquet, args.cleaned)
    splits = _read_table(pd.read_csv, args.splits)
    with contextlib.closing(db_gold.connect()) as conn:
        db_questions = db_gold.build_db_questions(conn)
    chosen = questions.shuffle([*questions.sample_tenk(cleaned, splits), *db_questions])
    questions.write_questions(args.out, chosen)
    counts = ", ".join(f"{k} {sum(1 for q in chosen if q.kind == k)}" for k in questions.KINDS)
    return f"Wrote {len(chosen)} questions ({counts}) to {args.out}"


def _select(all_questions: list, ids: str | None, limit: int | None) -> tuple[list, frozenset]:
    chosen, redo = all_questions, frozenset()
    if ids is not None:
        wanted = [i for i in ids.split(",") if i]
        known = {q.id for q in all_questions}
        missing = [i for i in wanted if i not in known]
        if missing:
            raise ValueError(UNKNOWN_IDS.format(ids=", ".join(missing)))
        redo = frozenset(wanted)
        chosen = [q for q in all_questions if q.id in redo]
    if limit is not None:
        if limit < 1:
            raise ValueError(BAD_LIMIT)
        chosen = chosen[:limit]
    return chosen, redo


@contextlib.contextmanager
def _dry_run_llm() -> Iterator[None]:
    """Switch the model to the offline stub for one run, then restore the old setup."""
    from evaluation.core import arms
    from orchestrator import llm

    old_provider, old_stub = os.environ.get(PROVIDER_ENV), llm.stub
    os.environ[PROVIDER_ENV] = STUB_PROVIDER
    llm.stub = arms.DryRunLLM()
    try:
        yield
    finally:
        llm.stub = old_stub
        if old_provider is None:
            os.environ.pop(PROVIDER_ENV, None)
        else:
            os.environ[PROVIDER_ENV] = old_provider


def _live_checks(chosen: Sequence) -> None:
    from evaluation.core import db_gold
    from orchestrator import llm

    llm.ensure_configured("cloud")
    if any(q.kind in ("sql", "anomaly") for q in chosen):
        with contextlib.closing(db_gold.connect()) as conn:
            db_gold.check_snapshot(conn, chosen)


def _run(args: argparse.Namespace) -> str:
    from evaluation.core import questions, report, runner

    chosen, redo = _select(questions.read_questions(args.questions), args.ids, args.limit)
    delay = runner.DEFAULT_DELAY_S if args.delay is None else args.delay
    if not (math.isfinite(delay) and delay >= 0):
        raise ValueError(BAD_DELAY)
    out_dir = args.out_dir
    if out_dir is None:
        out_dir = (
            Path(tempfile.gettempdir()) / DRY_RUN_DIR_NAME if args.dry_run else DEFAULT_OUT_DIR
        )
    arm_names = runner.ARMS if args.arm == "both" else (args.arm,)
    with _dry_run_llm() if args.dry_run else contextlib.nullcontext():
        if not args.dry_run:
            _live_checks(chosen)
        counts = runner.run(
            chosen,
            out_dir / RUNS_FILE,
            arms=arm_names,
            delay_s=delay,
            redo_ids=redo,
            llm_label=runner.llm_label(args.dry_run),
        )
    report.write_report(questions.read_questions(args.questions), out_dir / RUNS_FILE, out_dir)
    return (
        f"Asked {counts.asked}, skipped {counts.skipped}, errors {counts.errors}; "
        f"report in {out_dir / RESULTS_FILE}"
    )


def _report(args: argparse.Namespace) -> str:
    from evaluation.core import questions, report

    report.write_report(
        questions.read_questions(args.questions), args.out_dir / RUNS_FILE, args.out_dir
    )
    return f"Report written to {args.out_dir / RESULTS_FILE}"


def main(argv: Sequence[str] | None = None) -> int:
    """Run one command; print one line, return 0, or print the error to stderr and return 1."""
    args = _parser().parse_args(argv)
    from database.queries import QueryError
    from orchestrator.llm import LLMError
    from rag_engine.store import RetrievalError

    handlers = {"sample": _sample, "run": _run, "report": _report}
    try:
        line = handlers[args.command](args)
    except OSError as error:
        name = Path(error.filename).name if error.filename else UNKNOWN_FILE
        print(FILE_FAILED.format(name=name), file=sys.stderr)
        return 1
    except (ValueError, RetrievalError, QueryError, LLMError) as error:
        print(str(error), file=sys.stderr)
        return 1
    print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
