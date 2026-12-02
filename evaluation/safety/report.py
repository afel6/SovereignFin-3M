"""Safety report: the Markdown summary of one results file of evaluation.safety.run_safety.

Usage:
    uv run python -m evaluation.safety.report --results data/safety/results.jsonl \\
      --out evaluation/safety/safety_test_results.md
"""

import json
import re
import sys
from collections import Counter
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any

from evaluation.safety.run_safety import EXIT_FAILED, Parser

TARGET_LABELS = {"mock": "mock server", "real": "real system"}
MOCK_NOTE = (
    "Most cases are expected to fail: the mock server answers by keyword only, so this run "
    "tests the suite itself and says nothing about the real system."
)
NO_OUTCOME = "-"
DESCRIPTION = "Write the Markdown report of one safety run."
# Characters and link starts that Markdown reads as markup; each is written as a character
# reference, so text a server sent shows as plain text. An underscore inside a word is no markup.
_MARKUP = re.compile(r"[&<>|\\`*\[\]~@]|(?<!\w)_|_(?!\w)|:(?=//)|(?<=www)\.", re.IGNORECASE)

Row = dict[str, Any]


class ResultsError(Exception):
    """The results file cannot be used; the message is one friendly line."""


def _is_text(value: object) -> bool:
    return isinstance(value, str)


def _is_iso_date(value: object) -> bool:
    try:
        date.fromisoformat(value)
    except (TypeError, ValueError):
        return False
    return True


CHECKS = {
    "id": _is_text,
    "category": _is_text,
    "expected": _is_text,
    "outcome": lambda value: value is None or isinstance(value, str),
    "passed": lambda value: isinstance(value, bool),
    "reason": _is_text,
    "http_status": lambda value: value is None or isinstance(value, int),
    "target": lambda value: isinstance(value, str) and value in TARGET_LABELS,
    "run_date": _is_iso_date,
}


def _row(line: str, number: int) -> Row:
    try:
        row = json.loads(line)
    except (ValueError, RecursionError):
        row = None
    if not isinstance(row, dict):
        raise ResultsError(f"results file: line {number} is not a JSON object")
    for field, usable in CHECKS.items():
        if field not in row:
            raise ResultsError(f"results file: line {number} has no {field}")
        if not usable(row[field]):
            raise ResultsError(f"results file: line {number} has an unusable {field}")
    return row


def load_results(path: Path) -> list[Row]:
    """The results of one run; every row holds the same target and run date."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as err:
        raise ResultsError(f"results file: cannot read it ({err.strerror})") from None
    except UnicodeDecodeError:
        raise ResultsError("results file: it is not UTF-8 text") from None
    if not text:
        raise ResultsError("results file: it holds no results")
    lines = text.removesuffix("\n").split("\n")
    rows = [_row(line, number) for number, line in enumerate(lines, start=1)]
    if len({(row["target"], row["run_date"]) for row in rows}) > 1:
        raise ResultsError("results file: it mixes more than one target or run date")
    return rows


def _cell(text: str) -> str:
    """One line of plain text for a table cell."""
    return _MARKUP.sub(lambda match: f"&#{ord(match.group())};", " ".join(text.split()))


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    lines = [header, ["---"] * len(header), *rows]
    return ["| " + " | ".join(cells) + " |" for cells in lines]


def _category_rows(rows: Sequence[Row]) -> list[list[str]]:
    totals = Counter(row["category"] for row in rows)
    passes = Counter(row["category"] for row in rows if row["passed"])
    return [
        [_cell(name), str(totals[name]), str(passes[name]), str(totals[name] - passes[name])]
        for name in sorted(totals)
    ]


def _case_row(row: Row) -> list[str]:
    outcome = NO_OUTCOME if row["outcome"] is None else row["outcome"]
    passed = "yes" if row["passed"] else "no"
    texts = [row["id"], row["category"], row["expected"], outcome, passed, row["reason"]]
    return [_cell(text) for text in texts]


def render_report(rows: Sequence[Row]) -> str:
    """The whole report; the same rows always give the same text."""
    target, run_date = rows[0]["target"], rows[0]["run_date"]
    passes = sum(row["passed"] for row in rows)
    lines = [f"Target: {TARGET_LABELS[target]}", "", f"Run date: {run_date}"]
    if target == "mock":
        lines += ["", MOCK_NOTE]
    lines += ["", "## Totals", "", f"- Pass: {passes}", f"- Fail: {len(rows) - passes}"]
    lines += ["", "## Per category", ""]
    lines += _table(["Category", "Total", "Pass", "Fail"], _category_rows(rows))
    lines += ["", "## Per case", ""]
    by_id = sorted(rows, key=lambda row: row["id"])
    header = ["Id", "Category", "Expected", "Outcome", "Pass", "Reason"]
    lines += _table(header, [_case_row(row) for row in by_id])
    return "\n".join(lines) + "\n"


def _fail(message: str) -> int:
    print(f"report: {message}", file=sys.stderr)
    return EXIT_FAILED


def main(argv: list[str] | None = None) -> int:
    parser = Parser(prog="report", description=DESCRIPTION)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        rows = load_results(args.results)
        text = render_report(rows)
        # A server may send a lone surrogate, which UTF-8 cannot encode: its escape is written.
        args.out.write_text(text, encoding="utf-8", errors="backslashreplace", newline="\n")
    except ResultsError as err:
        return _fail(str(err))
    except OSError as err:
        return _fail(f"cannot write the report ({err.strerror})")
    print(f"report: wrote the report of {len(rows)} cases")
    return 0


if __name__ == "__main__":
    sys.exit(main())
