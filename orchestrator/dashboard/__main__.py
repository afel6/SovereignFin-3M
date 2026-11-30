"""Write the dashboard snapshot the app runs on without a server.

Usage: uv run --no-sync --env-file .env python -m orchestrator.dashboard snapshot --out PATH

The snapshot holds every dashboard shape and each known company's detail. The same database
and files give the same bytes, apart from generated_at. A snapshot over the size budget, or a
source that cannot be read, writes nothing: one line on stderr and exit 1.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from database.queries import QueryError
from orchestrator.dashboard import shapes

MAX_SNAPSHOT_BYTES = 2_000_000
TOO_LARGE = "snapshot: {size} bytes is over the {limit}-byte budget; nothing written."
SOURCE_UNREADABLE = "snapshot: a results file cannot be read ({error}); nothing written."
WRITE_FAILED = "snapshot: the output file cannot be written ({error})."
WROTE = "snapshot: wrote {size} bytes to {path}"


def render(snapshot: dict[str, Any]) -> bytes:
    """The snapshot as compact UTF-8 JSON with sorted keys and a final newline."""
    text = json.dumps(
        snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    return (text + "\n").encode("utf-8")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m orchestrator.dashboard",
        description="Write the dashboard data to one JSON file.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    snapshot = commands.add_parser("snapshot", help="write every dashboard shape to one file")
    snapshot.add_argument("--out", type=Path, required=True, help="the JSON file to write")
    return parser


def _write(data: bytes, out: Path) -> str | None:
    """Write the file; the result is the failure line, or None when it was written."""
    if len(data) > MAX_SNAPSHOT_BYTES:
        return TOO_LARGE.format(size=len(data), limit=MAX_SNAPSHOT_BYTES)
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)
    except OSError as err:
        return WRITE_FAILED.format(error=type(err).__name__)
    return None


def main(argv: list[str] | None = None) -> int:
    """Run the command; 0 when the snapshot was written, 1 when nothing was."""
    args = _parser().parse_args(argv)
    try:
        data = render(shapes.build_snapshot())
    except (QueryError, shapes.KGUnavailableError) as err:
        failure: str | None = f"snapshot: {err}"
    except OSError as err:
        failure = SOURCE_UNREADABLE.format(error=type(err).__name__)
    else:
        failure = _write(data, args.out)
    if failure:
        print(failure, file=sys.stderr)
        return 1
    print(WROTE.format(size=len(data), path=args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
