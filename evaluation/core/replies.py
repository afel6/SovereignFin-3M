"""The full reply of each benchmark ask, kept beside the run log as one JSON line per (id, arm).

A line is the reply of the last run-log row of its (id, arm): it carries that row's id, arm,
started_at and code_version, its error (null when the ask answered) and the /ask reply the arm
gave (null for an errored ask), with the row's latency_ms.
"""

import json
import os
from collections.abc import Mapping, Sequence
from pathlib import Path

from orchestrator.api_contract import AskResponse

REPLIES_FILE = "replies.jsonl"
KEY_FIELDS = ("id", "arm", "started_at", "code_version")
TEMP_SUFFIX = ".tmp"
REPLIES_NOT_UTF8 = "The replies file is not UTF-8 text; move it aside or use another --out-dir."

Pair = tuple[str, str]


def replies_path(runs_path: Path) -> Path:
    """The replies file beside a run log."""
    return runs_path.with_name(REPLIES_FILE)


def reply_line(row: Mapping[str, str], reply: AskResponse | None) -> str:
    """The JSON line (newline included) of one run-log row and the reply its ask gave."""
    body = None
    if reply is not None:
        timed = reply.model_copy(update={"latency_ms": int(row["latency_ms"])})
        body = timed.model_dump(mode="json")
    record = {
        **{name: row[name] for name in KEY_FIELDS},
        "error": row["error"] or None,
        "reply": body,
    }
    return json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n"


def _key(line: str) -> tuple[str, ...] | None:
    """The key fields of a line, or None for a line that is not a reply line."""
    try:
        data = json.loads(line)
    except ValueError:
        return None
    if not isinstance(data, dict) or not all(isinstance(data.get(f), str) for f in KEY_FIELDS):
        return None
    return tuple(data[f] for f in KEY_FIELDS)


def _pair(line: str) -> Pair | None:
    key = _key(line)
    return None if key is None else (key[0], key[1])


def _read(path: Path) -> tuple[str, list[str]]:
    """The file's text and its non-empty lines, each with a newline; a missing file is empty."""
    if not path.exists():
        return "", []
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as error:
        raise ValueError(REPLIES_NOT_UTF8) from error
    return text, [line + "\n" for line in text.split("\n") if line]


def _rewrite(path: Path, text: str) -> None:
    """Replace the file with this text in one step."""
    temp = path.with_name(path.name + TEMP_SUFFIX)
    temp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(temp, path)


def sync(path: Path, runs: Sequence[Mapping[str, str]]) -> frozenset[Pair]:
    """Keep only the line of each (id, arm)'s last run-log row; return the pairs that have one.

    A line of an earlier row or of no row, a repeated line, a line that is not a reply line and
    a cut-off last line are dropped; the file is rewritten only when its text changes.
    """
    final = {(r["id"], r["arm"]): tuple(r[f] for f in KEY_FIELDS) for r in runs}
    text, lines = _read(path)
    kept: dict[Pair, str] = {}
    for line in lines:
        key = _key(line)
        if key is not None and final.get((key[0], key[1])) == key:
            kept.setdefault((key[0], key[1]), line)
    new_text = "".join(kept.values())
    if new_text != text:
        _rewrite(path, new_text)
    return frozenset(kept)


def write_reply(path: Path, row: Mapping[str, str], reply: AskResponse | None) -> None:
    """Add the line of one row at the end of the file.

    Call sync before the first write, so the file ends with a whole line.
    """
    line = reply_line(row, reply)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(line)


def drop_earlier(path: Path, pair: Pair) -> None:
    """Remove the earlier lines of one (id, arm), keeping the file's last line, its newest."""
    _, lines = _read(path)
    *earlier, newest = lines
    kept = [line for line in earlier if _pair(line) != pair]
    _rewrite(path, "".join([*kept, newest]))
