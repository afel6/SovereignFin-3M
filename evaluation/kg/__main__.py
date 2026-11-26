"""Command line: compare the answering graph with and without the knowledge-graph route."""

from __future__ import annotations

import argparse
import contextlib
import datetime
import math
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

from atlas_kv import index
from database.queries import QueryError
from evaluation.kg import harness, questions, report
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
TRIPLES_UNREADABLE = "The knowledge graph file cannot be read: build it again."
BAD_PACE = "--pace must be a finite number, 0 or more."
FILE_FAILED = "A file could not be read or written: {reason}."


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


@contextlib.contextmanager
def _open_outcomes(path: Path) -> Iterator[Callable[[str], Callable[[harness.Outcome], None]]]:
    """Open the outcomes file; yield a maker of per-level writers that flush every line."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle = path.open("w", encoding="utf-8", newline="\n")
    except OSError as error:
        raise ValueError(OUTCOMES_UNWRITABLE) from error

    def writer(level: str) -> Callable[[harness.Outcome], None]:
        def write(outcome: harness.Outcome) -> None:
            try:
                handle.write(report.outcome_line(level, outcome) + "\n")
                handle.flush()
            except OSError as error:
                raise ValueError(OUTCOMES_UNWRITABLE) from error

        return write

    try:
        yield writer
    except BaseException as earlier:  # its message wins over a failed close
        try:
            handle.close()
        except OSError as error:
            earlier.add_note(f"The outcomes file could not be closed either: {error}")
        raise
    try:
        handle.close()
    except OSError as error:
        raise ValueError(OUTCOMES_UNWRITABLE) from error


def _check_options(args: argparse.Namespace) -> None:
    """Refuse a bad option or a missing LLM key before anything is written or asked."""
    if not (math.isfinite(args.pace) and args.pace >= 0):
        raise ValueError(BAD_PACE)
    if args.live > 0:
        llm.ensure_configured("cloud")


def _run(args: argparse.Namespace, kg_dir: Path) -> tuple[list, list, int, dict]:
    index.get_index(kg_dir)
    asked = _load(args, kg_dir)
    graphs = graph.build_graphs(None)
    live: list[harness.Outcome] = []
    used = 0
    with _open_outcomes(args.outcomes) as writer:
        retrieval = harness.run_retrieval(graphs, asked, on_outcome=writer("retrieval"))
        control = harness.nonsense_control(asked)
        picked = harness.sample(asked, args.live) if args.live > 0 else []
        if picked:
            live, used = harness.run_live(
                graphs, picked, args.pace, args.max_calls, on_outcome=writer("live")
            )
    meta = {
        "date": datetime.date.today().isoformat(),
        "questions": len(asked),
        "split": args.split,
        "live_questions": len(live) // 2,
        "live_ids": list(dict.fromkeys(o.question_id for o in live)),
        "control": control,
    }
    return retrieval, live, used, meta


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
        retrieval, live, used, meta = _run(args, kg_dir)
        _write_report(args.out, report.render(retrieval, live, used, meta))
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
