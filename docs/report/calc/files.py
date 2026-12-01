"""Reading inputs, checking fields and writing Markdown for the report calculations."""

import json
import math
from collections.abc import Sequence
from pathlib import Path
from typing import Any

# Shape kinds for check(); each text completes "must be ...".
TEXT = "a non-empty text"
STR = "a text"
NUMBER = "a finite number"
POSITIVE = "a number above 0"
ANY = None


class CalcError(Exception):
    """An expected failure, told to the user as one line."""


def load_json(path: Path) -> dict:
    """Read one UTF-8 JSON object; a bad file raises CalcError naming it."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as err:
        raise CalcError(f"invalid JSON in {path.name} at line {err.lineno}: {err.msg}") from err
    except UnicodeDecodeError as err:
        raise CalcError(f"{path.name} is not UTF-8 text") from err
    if not isinstance(data, dict):
        raise CalcError(f"{path.name} must hold one JSON object")
    return data


def need(mapping: dict, key: str, where: str) -> Any:
    """Return mapping[key], or raise CalcError naming the missing field."""
    if not isinstance(mapping, dict) or key not in mapping:
        raise CalcError(f"{where}: missing field '{key}'")
    return mapping[key]


def number(mapping: dict, key: str, where: str, low: float = 0.0) -> float:
    """Return the "value" of an assumption as a number of at least low."""
    entry = need(mapping, key, where)
    raw = need(entry, "value", f"{where}.{key}")
    if not _fits(raw, NUMBER) or raw < low:
        raise CalcError(f"{where}.{key}: value must be a number of at least {low:g}")
    return float(raw)


def whole(value: object, where: str, low: int, high: int | None = None) -> int:
    """Return value if it is a whole number from low to high (no upper end when high is None)."""
    in_range = isinstance(value, int) and not isinstance(value, bool) and value >= low
    if not in_range or (high is not None and value > high):
        span = f"of at least {low}" if high is None else f"from {low} to {high}"
        raise CalcError(f"{where} must be a whole number {span}")
    return value


def _fits(node: object, kind: str) -> bool:
    if kind in (TEXT, STR):
        return isinstance(node, str) and (kind == STR or node != "")
    if isinstance(node, bool) or not isinstance(node, int | float):
        return False
    try:
        finite = math.isfinite(node)
    except OverflowError:
        return False
    return finite and (kind == NUMBER or node > 0)


def check(node: object, schema: object, where: str) -> None:
    """Raise CalcError naming the first place where node does not have the shape of schema.

    A schema is ANY, a kind (TEXT, STR, NUMBER, POSITIVE), [item schema] for a list, or a dict
    of field schemas: a field name ending in "?" is optional and "*" stands for every field.
    """
    if schema is ANY:
        return
    if isinstance(schema, str):
        if not _fits(node, schema):
            raise CalcError(f"{where}: must be {schema}")
    elif isinstance(schema, list):
        if not isinstance(node, list):
            raise CalcError(f"{where}: must be a list")
        for n, item in enumerate(node):
            check(item, schema[0], f"{where}[{n}]")
    else:
        if not isinstance(node, dict):
            raise CalcError(f"{where}: must be an object")
        _check_fields(node, schema, where)


def _check_fields(node: dict, schema: dict, where: str) -> None:
    for key, sub in schema.items():
        if key == "*":
            for name, child in node.items():
                check(child, sub, f"{where}.{name}")
        elif key.endswith("?"):
            if key[:-1] in node:
                check(node[key[:-1]], sub, f"{where}.{key[:-1]}")
        else:
            check(need(node, key, where), sub, f"{where}.{key}")


def num(value: float, places: int = 2) -> str:
    """Format a number with thousands separators and fixed decimals."""
    return f"{value:,.{places}f}"


def md_table(headers: Sequence[str], rows: Sequence[Sequence[object]]) -> str:
    """Render a Markdown table; every cell is shown with str()."""
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(str(cell) for cell in row) + " |" for row in rows]
    return "\n".join(lines)


def write_text(path: Path, text: str) -> None:
    """Write UTF-8 text with LF line endings."""
    path.write_text(text, encoding="utf-8", newline="\n")


def shown(path: Path) -> str:
    """The path relative to the working folder when it is inside it, else as given."""
    try:
        return path.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def write_error(err: OSError) -> str:
    """One line for a failed write that names the target without the full path."""
    target = Path(err.filename) if err.filename else None
    where = shown(target) if target else "the output folder"
    if target is not None and target.is_dir():
        return f"cannot write {where}: it is a folder, not a file"
    if isinstance(err, PermissionError):
        return f"cannot write {where}: permission denied"
    return f"cannot write {where}: {err.strerror or type(err).__name__}"
