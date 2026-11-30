"""Command line: build the knowledge graph files or export the key-value dataset."""

import argparse
import sys
from pathlib import Path

RELATIONS_SHOWN = ("operates_in_sector", "supplied_by", "pays_late_to", "shares_vendor_with")
NEEDS_RAG = (
    "Building the knowledge graph needs the retrieval engine's packages: run `uv sync --group rag`."
)
WRITE_FAILED = "Could not write the key-value dataset: {reason}."
FILE_FAILED = "A file could not be read or written: {reason}."


def _parser() -> argparse.ArgumentParser:
    from atlas_kv import build, index

    parser = argparse.ArgumentParser(prog="atlas_kv")
    sub = parser.add_subparsers(dest="command", required=True)
    make = sub.add_parser("build", help="build the knowledge graph files")
    make.add_argument("--data-dir", default=str(build.DATA_DIR))
    make.add_argument("--out-dir", default=str(index.KG_DIR))
    export = sub.add_parser("kg2kv", help="write the key-value dataset of the core triples")
    export.add_argument("--out-dir", required=True)
    export.add_argument("--data-dir", default=str(build.DATA_DIR))
    return parser


def _build(data_dir: str, out_dir: str) -> int:
    from atlas_kv import build

    try:
        from rag_engine.store import RetrievalError
    except ModuleNotFoundError:
        raise build.BuildError(NEEDS_RAG) from None
    try:
        report = build.build(data_dir=Path(data_dir), out_dir=Path(out_dir))
    except RetrievalError as exc:
        raise build.BuildError(str(exc)) from None
    counts = ", ".join(f"{report.by_relation.get(r, 0)} {r}" for r in RELATIONS_SHOWN)
    print(
        f"Built the knowledge graph in {out_dir}: {report.total} triples "
        f"({counts}; {report.merged} merged)."
    )
    for note in report.notes:
        print(note)
    return 0


def _kg2kv(data_dir: str, out_dir: str) -> int:
    from atlas_kv import build, kg2kv

    triples, notes = build.core_triples(Path(data_dir), build.REFERENCE_CSV)
    try:
        summary = kg2kv.write_dataset(triples, Path(out_dir))
    except OSError as exc:
        reason = exc.strerror or type(exc).__name__
        raise build.BuildError(WRITE_FAILED.format(reason=reason)) from None
    items = summary["train_items"] + summary["test_items"]
    split = summary["split_index"]
    print(f"Wrote the key-value dataset in {out_dir}: {items} items (split_index {split}).")
    for note in notes:
        print(note)
    return 0


def main(argv: list[str] | None = None) -> int:
    """Run the command line and return the exit code."""
    args = _parser().parse_args(argv)
    from atlas_kv.build import BuildError

    try:
        if args.command == "build":
            return _build(args.data_dir, args.out_dir)
        return _kg2kv(args.data_dir, args.out_dir)
    except (BuildError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
    except OSError as exc:
        print(FILE_FAILED.format(reason=exc.strerror or type(exc).__name__), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
