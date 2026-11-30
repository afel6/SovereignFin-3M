"""Command line: compare the answering graph with and without the knowledge-graph route."""

from __future__ import annotations

import argparse
import contextlib
import math
import os
import sys
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from atlas_kv import index
from database.queries import QueryError
from evaluation.core import runner
from evaluation.kg import harness, outcome_io, questions, report
from orchestrator import graph, llm
from rag_engine.store import RetrievalError

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = REPO_ROOT / "evaluation" / "kg" / "results.md"
DEFAULT_OUTCOMES = REPO_ROOT / "evaluation" / "kg" / "outcomes.jsonl"
DEFAULT_PACE_S = 3.0
DEFAULT_MAX_CALLS = 80
REPORT_UNWRITABLE = "The report cannot be written: choose an --out file in a writable folder."
OUTCOMES_UNWRITABLE = (
    "The outcomes file cannot be written: choose an --outcomes file in a writable folder."
)
RUN_UNWRITABLE = "The run file cannot be written: choose an --outcomes file in a writable folder."
TRIPLES_UNREADABLE = "The knowledge graph file cannot be read: build it again."
BAD_PACE = "--pace must be a finite number, 0 or more."
KEEP_WITH_LIVE = "--keep-live and --live cannot be used together."
RENDER_ALONE = "--render cannot be used with --live or --keep-live."
NO_LIVE_TO_KEEP = "--keep-live found no live run to keep: run with --live first."
NO_RETRIEVAL = "The run file {name} has no retrieval level: run the comparison first."
TEMP_SUFFIX = ".tmp"
FILE_FAILED = "A file could not be read or written: {reason}."
RETRIEVAL, LIVE = outcome_io.RETRIEVAL, outcome_io.LIVE
Writers = Callable[[str], Callable[[harness.Outcome], None]]
Lookup = Mapping[outcome_io.Key, Mapping[str, object]]
Outcomes = list[harness.Outcome]


@dataclass(frozen=True)
class Prior:
    """What an earlier run left: its lines, its run file, and the --previous lookup."""

    lines: tuple[outcome_io.Line, ...] = ()
    run: Mapping[str, object] | None = None
    lookup: Lookup | None = None


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Read the command line."""
    parser = argparse.ArgumentParser(prog="python -m evaluation.kg", description=__doc__)
    parser.add_argument("--split", choices=("test", "dev"), default="test")
    parser.add_argument("--kg-dir", type=Path, default=None)
    parser.add_argument("--live", type=int, default=0, help="questions to ask the real LLM")
    parser.add_argument(
        "--pace", type=float, default=DEFAULT_PACE_S, help="seconds between LLM calls"
    )
    parser.add_argument("--max-calls", type=int, default=DEFAULT_MAX_CALLS)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--outcomes", type=Path, default=DEFAULT_OUTCOMES)
    parser.add_argument(
        "--keep-live", action="store_true", help="keep the live lines of the earlier run"
    )
    parser.add_argument(
        "--render", action="store_true", help="write only the report, from the earlier run"
    )
    parser.add_argument("--previous", type=Path, default=None, help="earlier outcomes file")
    return parser.parse_args(argv)


def _load(args: argparse.Namespace, kg_dir: Path) -> list[questions.KGQuestion]:
    path = kg_dir / index.TRIPLES_FILE
    try:
        triples = questions.load_triples(path)
    except OSError as error:
        reason = error.strerror or type(error).__name__
        raise ValueError(
            f"The knowledge graph file {path.name} cannot be read: {reason}."
        ) from error
    except (ValueError, KeyError, TypeError) as error:
        raise ValueError(TRIPLES_UNREADABLE) from error
    return questions.build_questions(triples, held_out=args.split == "test")


class Staging:
    """The outcomes and run files of one run, written beside their names until it finishes."""

    def __init__(self, path: Path, lookup: Lookup | None) -> None:
        self.path = path
        self.run_file = outcome_io.run_path(path)
        self.temp = path.with_name(path.name + TEMP_SUFFIX)
        self.run_temp = self.run_file.with_name(self.run_file.name + TEMP_SUFFIX)
        self.lookup = lookup
        self.has_run = False
        try:
            if path.is_dir() or self.run_file.is_dir():
                raise IsADirectoryError(path.name)
            path.parent.mkdir(parents=True, exist_ok=True)
            self.handle = self.temp.open("w", encoding="utf-8", newline="\n")
        except OSError as error:
            raise ValueError(OUTCOMES_UNWRITABLE) from error

    def writer(self, level: str) -> Callable[[harness.Outcome], None]:
        """A function that writes and flushes one outcomes line of `level`."""

        def write(outcome: harness.Outcome) -> None:
            if level == RETRIEVAL and self.lookup is not None:
                outcome = outcome_io.with_previous(level, outcome, self.lookup)
            try:
                self.handle.write(report.outcome_line(level, outcome) + "\n")
                self.handle.flush()
            except OSError as error:
                raise ValueError(OUTCOMES_UNWRITABLE) from error

        return write

    def stage_run(self, run: Mapping[str, object]) -> None:
        """Write the run file to its temporary name."""
        try:
            outcome_io.write_run(self.run_temp, run)
        except OSError as error:
            raise ValueError(RUN_UNWRITABLE) from error
        self.has_run = True

    def commit(self) -> None:
        """Close the outcomes file and put both files onto their final names."""
        try:
            self.handle.close()
            os.replace(self.temp, self.path)
        except OSError as error:
            raise ValueError(OUTCOMES_UNWRITABLE) from error
        if self.has_run:
            try:
                os.replace(self.run_temp, self.run_file)
            except OSError as error:
                raise ValueError(RUN_UNWRITABLE) from error

    def discard(self) -> None:
        """Remove the temporary files and leave the earlier files as they were."""
        with contextlib.suppress(OSError):
            self.handle.close()
        for temp in (self.temp, self.run_temp):
            # a temp file that cannot be removed must not hide the error that ended the run
            with contextlib.suppress(OSError):
                temp.unlink()


@contextlib.contextmanager
def _open_outcomes(path: Path, lookup: Lookup | None = None) -> Iterator[Staging]:
    """Stage the outcomes file; the files replace the earlier ones only when the block ends well.

    The outcomes file is put in place before the run file: if the run file then cannot be put
    in place, the run ends with one error line and the new outcomes file beside the old run file.

    With a `lookup`, each retrieval line also carries what the earlier file held for that ask.
    """
    staging = Staging(path, lookup)
    try:
        yield staging
        staging.commit()
    except BaseException:
        staging.discard()
        raise


def _check_options(args: argparse.Namespace) -> None:
    """Refuse a bad option or a missing LLM key before anything is written or asked."""
    if not (math.isfinite(args.pace) and args.pace >= 0):
        raise ValueError(BAD_PACE)
    if args.keep_live and args.live > 0:
        raise ValueError(KEEP_WITH_LIVE)
    if args.render and (args.live > 0 or args.keep_live):
        raise ValueError(RENDER_ALONE)
    if args.live > 0:
        llm.ensure_configured("cloud")


def _read_prior(args: argparse.Namespace) -> Prior:
    """Read every earlier file this run needs, fully, before any output file is opened."""
    lines: tuple[outcome_io.Line, ...] = ()
    run = None
    if args.keep_live or args.render:
        lines = tuple(outcome_io.read_outcomes(args.outcomes))
        run = outcome_io.read_run(outcome_io.run_path(args.outcomes))
        if args.keep_live and not run.get(LIVE):
            raise ValueError(NO_LIVE_TO_KEEP)
        if args.render and not run.get(RETRIEVAL):
            raise ValueError(NO_RETRIEVAL.format(name=outcome_io.run_path(args.outcomes).name))
    lookup = outcome_io.previous_lookup(args.previous) if args.previous else None
    return Prior(lines, run, lookup)


def _tagged(level: str, rows: Outcomes, lookup: Lookup | None) -> Outcomes:
    if lookup is None:
        return rows
    return [outcome_io.with_previous(level, row, lookup) for row in rows]


def _stamp() -> tuple[str, str]:
    now = datetime.now(UTC)
    return now.date().isoformat(), now.strftime("%H:%M")


def _section(started: tuple[str, str], version: str, **extra: object) -> dict[str, object]:
    """A run-file section for a level that began at `started` and ends now."""
    return {
        "date": started[0],
        "started": started[1],
        "ended": _stamp()[1],
        "code_version": version,
        **extra,
    }


def _retrieval_level(
    args: argparse.Namespace,
    graphs: graph.Graphs,
    asked: list[questions.KGQuestion],
    writers: Writers,
    prior: Prior,
    version: str,
) -> tuple[Outcomes, dict[str, object]]:
    started = _stamp()
    rows = harness.run_retrieval(graphs, asked, on_outcome=writers(RETRIEVAL))
    control = {rel: list(pair) for rel, pair in harness.nonsense_control(asked).items()}
    section = _section(
        started,
        version,
        split=args.split,
        questions=len(asked),
        control=control,
        all_evidence=True,
    )
    return _tagged(RETRIEVAL, rows, prior.lookup), section


def _live_level(
    args: argparse.Namespace,
    graphs: graph.Graphs,
    asked: list[questions.KGQuestion],
    writers: Writers,
    prior: Prior,
    version: str,
) -> tuple[Outcomes, dict[str, object] | None]:
    if args.keep_live:
        kept = [harness.rescored(row) for level, row in prior.lines if level == LIVE]
        for row in kept:
            writers(LIVE)(row)
        return kept, dict((prior.run or {})[LIVE])  # type: ignore[call-overload]
    picked = harness.sample(asked, args.live) if args.live > 0 else []
    if not picked:
        return [], None
    started = _stamp()
    rows, used = harness.run_live(
        graphs, picked, args.pace, args.max_calls, on_outcome=writers(LIVE)
    )
    section = _section(
        started,
        version,
        calls_used=used,
        max_calls=args.max_calls,
        pace_s=args.pace,
        all_evidence=True,
    )
    return rows, section


def _run(args: argparse.Namespace, kg_dir: Path, prior: Prior) -> tuple[Outcomes, Outcomes, dict]:
    index.get_index(kg_dir)
    asked = _load(args, kg_dir)
    graphs = graph.build_graphs(None)
    version = runner.code_version()
    with _open_outcomes(args.outcomes, prior.lookup) as staging:
        writers = staging.writer
        retrieval, retrieval_run = _retrieval_level(args, graphs, asked, writers, prior, version)
        live, live_run = _live_level(args, graphs, asked, writers, prior, version)
        run = {RETRIEVAL: retrieval_run, LIVE: live_run}
        staging.stage_run(run)
    return retrieval, live, run


def _stored(prior: Prior) -> tuple[Outcomes, Outcomes, Mapping[str, object]]:
    """The earlier run as it is scored now, with no ask made."""

    def level(name: str) -> Outcomes:
        return [harness.rescored(row) for kind, row in prior.lines if kind == name]

    return _tagged(RETRIEVAL, level(RETRIEVAL), prior.lookup), level(LIVE), prior.run or {}


def _summary_line(retrieval: list, live: list) -> str:
    stats = report.summarize(retrieval)
    parts = [
        f"{cfg} evidence hit {stats[(report.ALL, cfg)]['evidence_hit']:.1%}"
        for cfg in harness.CONFIGS
    ]
    if live:
        stats = report.summarize(live)
        parts += [
            f"{cfg} answer hit {stats[(report.ALL, cfg)]['answer_hit']:.1%}"
            for cfg in harness.CONFIGS
        ]
    return "; ".join(parts)


def _write_report(out: Path, text: str) -> None:
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8", newline="\n")
    except OSError as error:
        raise ValueError(REPORT_UNWRITABLE) from error


def main(argv: list[str] | None = None) -> int:
    """Run the comparison, write the report and print one summary line."""
    args = parse_args(argv)
    kg_dir = args.kg_dir if args.kg_dir is not None else index.KG_DIR
    saved_dir = index.KG_DIR
    index.KG_DIR = kg_dir
    try:
        _check_options(args)
        prior = _read_prior(args)
        if args.render:
            retrieval, live, run = _stored(prior)
        else:
            retrieval, live, run = _run(args, kg_dir, prior)
        _write_report(args.out, report.render(retrieval, live, run))
    except (ValueError, RetrievalError, QueryError, llm.LLMError, NotImplementedError) as error:
        print(str(error), file=sys.stderr)
        return 1
    except OSError as error:
        print(FILE_FAILED.format(reason=error.strerror or type(error).__name__), file=sys.stderr)
        return 1
    finally:
        index.KG_DIR = saved_dir
    print(_summary_line(retrieval, live))
    return 0


if __name__ == "__main__":
    sys.exit(main())
