"""Command line: pre-fetch the embedding models and build the passage index."""

import argparse
import os
import sys
from pathlib import Path

from rag_engine import api


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rag_engine")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("prefetch-models", help="download the embedding models")
    build = sub.add_parser("build-index", help="build the Qdrant passage index")
    build.add_argument("--cleaned", default=str(api.DEFAULT_CLEANED))
    return parser


def _prefetch() -> int:
    from rag_engine import embedding

    embedding.prefetch_models()
    print("Embedding models are ready in data/models.")
    return 0


def _build(cleaned: str) -> int:
    from rag_engine import store

    count = api.build_index(Path(cleaned))
    print(f"Indexed {count} passages into Qdrant collection {store.COLLECTION}.")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Run the command line and return the exit code."""
    args = _parser().parse_args(argv)
    if args.command == "prefetch-models":
        # The pre-fetch runs online on purpose; drop the flag before any Hugging Face import.
        os.environ.pop("HF_HUB_OFFLINE", None)
    from rag_engine.store import RetrievalError

    try:
        if args.command == "prefetch-models":
            return _prefetch()
        return _build(args.cleaned)
    except RetrievalError as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
