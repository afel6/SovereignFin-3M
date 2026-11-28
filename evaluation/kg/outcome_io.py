"""Reading and writing the outcomes file and the run file that sits next to it."""

from __future__ import annotations

import dataclasses
import json
import re
from collections.abc import Mapping
from pathlib import Path

from evaluation.kg.harness import Outcome
from evaluation.kg.scoring import Record

RUN_SUFFIX = ".run.json"
RETRIEVAL = "retrieval"
LIVE = "live"
RUN_INDENT = 1
LEVELS = (RETRIEVAL, LIVE)
CONTROL_PAIR_SIZE = 2
OUTCOMES_UNREADABLE = "The outcomes file {name} cannot be read: choose another --outcomes file."
RUN_UNREADABLE = "The run file {name} cannot be read: run the comparison again."
PREVIOUS_UNREADABLE = "The earlier outcomes file {name} cannot be read: check --previous."
PREVIOUS_KEYS = ("outcome", "route", "kg_relations", "evidence_hit", "answer_hit")

QUESTION_ID = re.compile(r".*:[0-9]+", re.DOTALL)
BAD_QUESTION_ID = "question_id does not end in an index"

Key = tuple[str, str, str]
Line = tuple[str, Outcome]


def run_path(outcomes: Path) -> Path:
    """The run file that belongs to an outcomes file."""
    return outcomes.with_suffix(RUN_SUFFIX)


_REQUIRED = object()
_TEXT, _TEXT_OR_NONE = (str,), (str, type(None))


def _get(obj: Mapping[str, object], key: str, types: tuple, default: object = _REQUIRED):
    """The value stored under `key`, which must be one of `types` (a bool is no int here)."""
    value = obj[key] if default is _REQUIRED else obj.get(key, default)
    if not isinstance(value, types) or (isinstance(value, bool) and bool not in types):
        raise ValueError(f"{key} holds a value of the wrong type")
    return value


def _list(obj: Mapping[str, object], key: str, item_types: tuple, default: object = _REQUIRED):
    """The list stored under `key` as a tuple, every item one of `item_types`."""
    if default is not _REQUIRED and key not in obj:
        return tuple(default)  # type: ignore[arg-type]
    items = _get(obj, key, (list,))
    for item in items:
        if not isinstance(item, item_types):
            raise ValueError(f"{key} holds an item of the wrong type")
    return tuple(items)


def _records(obj: Mapping[str, object]) -> tuple[Record, ...]:
    records = []
    for item in _list(obj, "evidence", (dict,), ()):
        texts = [_get(item, key, _TEXT) for key in ("source", "name", "text")]
        records.append(
            Record(texts[0], texts[1], _get(item, "ticker", _TEXT_OR_NONE, None), texts[2])
        )
    return tuple(records)


def _padded(values: tuple, size: int, fill: object) -> tuple:
    return values + (fill,) * max(size - len(values), 0)


def _citation_lists(obj: Mapping[str, object], size: int) -> tuple[tuple, tuple, tuple]:
    """The cited texts, sources and tickers; lists that are present must match the citations,
    keys an older line lacks are filled with "" / None."""
    texts = _list(obj, "citation_texts", _TEXT)
    sources = _list(obj, "citation_sources", _TEXT, ())
    tickers = _list(obj, "citation_tickers", _TEXT_OR_NONE, ())
    newer = "citation_sources" in obj or "citation_tickers" in obj
    present = [texts, sources, tickers] if newer else []
    if any(len(kept) != size for kept in present) or len(texts) > size:
        raise ValueError("the citation lists differ in length")
    # an older line names no source per citation: "" matches no answering record
    return _padded(texts, size, ""), _padded(sources, size, ""), _padded(tickers, size, None)


def _checked_previous(previous: Mapping[str, object] | None) -> dict[str, object] | None:
    """The stored `previous` object with its five fields of the types this code writes."""
    if previous is None:
        return None
    kinds = (_TEXT, (list,), (list,), (bool,), (bool,))
    for key, kind in zip(PREVIOUS_KEYS, kinds, strict=True):
        value = _get(previous, key, kind)
        if kind == (list,) and not all(isinstance(item, str) for item in value):
            raise ValueError(f"previous {key} holds an item of the wrong type")
    return dict(previous)


def _question_id(obj: Mapping[str, object]) -> str:
    """The question id, which must end in ":<digits>" so its template index can be read."""
    value = _get(obj, "question_id", _TEXT)
    if not QUESTION_ID.fullmatch(value):
        raise ValueError(BAD_QUESTION_ID)
    return value


def outcome_from_line(obj: Mapping[str, object]) -> Line:
    """The (level, outcome) of one outcomes line; keys that older lines lack get defaults.

    A stored value of the wrong type is a ValueError.
    """
    citations = _list(obj, "citations", _TEXT)
    texts, sources, tickers = _citation_lists(obj, len(citations))
    previous = _get(obj, "previous", (dict, type(None)), None)
    outcome = Outcome(
        question_id=_question_id(obj),
        relation=_get(obj, "relation", _TEXT),
        config=_get(obj, "arm", _TEXT),
        outcome=_get(obj, "outcome", _TEXT),
        route=_list(obj, "route", _TEXT),
        evidence_hit=_get(obj, "evidence_hit", (bool,)),
        answer_hit=_get(obj, "answer_hit", (bool,)),
        error=_get(obj, "error", _TEXT_OR_NONE),
        citations=citations,
        answer=_get(obj, "answer", _TEXT),
        kg_relations=_list(obj, "kg_relations", _TEXT),
        attempts=_get(obj, "attempts", (int,)),
        kg_facts=_list(obj, "kg_facts", _TEXT),
        citation_texts=texts,
        question=_get(obj, "question", _TEXT, ""),
        head=_get(obj, "head", _TEXT, ""),
        ticker=_get(obj, "ticker", _TEXT_OR_NONE, None),
        gold=_list(obj, "gold", _TEXT, ()),
        latency_ms=_get(obj, "latency_ms", (int, type(None)), None),
        evidence=_records(obj),
        citation_sources=sources,
        citation_tickers=tickers,
        lenient_evidence_hit=_get(obj, "lenient_evidence_hit", (bool,), False),
        lenient_answer_hit=_get(obj, "lenient_answer_hit", (bool,), False),
        previous=_checked_previous(previous),
    )
    return _get(obj, "level", _TEXT), outcome


def _read_objects(path: Path, message: str) -> list[Mapping[str, object]]:
    try:
        text = path.read_text(encoding="utf-8")
        objects = [json.loads(line) for line in text.splitlines() if line.strip()]
    except (OSError, ValueError) as error:
        raise ValueError(message.format(name=path.name)) from error
    if not all(isinstance(obj, dict) for obj in objects):
        raise ValueError(message.format(name=path.name))
    return objects


def read_outcomes(path: Path, message: str = OUTCOMES_UNREADABLE) -> list[Line]:
    """Every line of an outcomes file, in file order; a bad file is one friendly ValueError."""
    lines = []
    for obj in _read_objects(path, message):
        try:
            lines.append(outcome_from_line(obj))
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            raise ValueError(message.format(name=path.name)) from error
    return lines


def previous_lookup(path: Path) -> dict[Key, dict[str, object]]:
    """The stored result of every (level, question_id, arm) of an earlier outcomes file."""
    found: dict[Key, dict[str, object]] = {}
    for level, row in read_outcomes(path, PREVIOUS_UNREADABLE):
        found[(level, row.question_id, row.config)] = {
            key: list(value) if isinstance(value, tuple) else value
            for key in PREVIOUS_KEYS
            for value in (getattr(row, key),)
        }
    return found


def with_previous(level: str, row: Outcome, lookup: Mapping[Key, Mapping[str, object]]) -> Outcome:
    """The outcome carrying what the earlier file holds for the same ask, else None."""
    earlier = lookup.get((level, row.question_id, row.config))
    return dataclasses.replace(row, previous=dict(earlier) if earlier else None)


def _pair_ok(pair: object) -> bool:
    return (
        isinstance(pair, list)
        and len(pair) == CONTROL_PAIR_SIZE
        and all(isinstance(n, int) and not isinstance(n, bool) for n in pair)
    )


def _section_ok(section: object) -> bool:
    """A run-file level is null or an object; its control values are [hits, groups] pairs."""
    if section is None:
        return True
    if not isinstance(section, dict):
        return False
    control = section.get("control") or {}
    return isinstance(control, dict) and all(_pair_ok(pair) for pair in control.values())


def read_run(path: Path) -> dict[str, object]:
    """The run file next to an outcomes file; a bad file is one friendly ValueError."""
    message = RUN_UNREADABLE.format(name=path.name)
    try:
        run = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(message) from error
    if not isinstance(run, dict) or not all(_section_ok(run.get(level)) for level in LEVELS):
        raise ValueError(message)
    return run


def write_run(path: Path, run: Mapping[str, object]) -> None:
    """Write the run file; an OS error is left to the caller."""
    text = json.dumps(run, ensure_ascii=False, indent=RUN_INDENT) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")
