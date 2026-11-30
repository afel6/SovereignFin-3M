"""The outcomes line, the run file and the --previous lookup."""

import json
from pathlib import Path

import pytest

from evaluation.kg import outcome_io
from evaluation.kg.harness import Outcome
from evaluation.kg.report import outcome_line
from evaluation.kg.scoring import Record
from evaluation.kg.tests.kg_fakes import OUTCOME_KEYS

OLD_KEYS = OUTCOME_KEYS[:15]
NEW_KEYS = OUTCOME_KEYS[15:]
FACT = "Apple Inc. operates_in_sector Information Technology"
PREVIOUS = {
    "outcome": "not_found",
    "route": ["rag"],
    "kg_relations": [],
    "evidence_hit": False,
    "answer_hit": False,
}


def full_outcome(**changes) -> Outcome:
    fields = {
        "question_id": "operates_in_sector:AAPL:0",
        "relation": "operates_in_sector",
        "config": "kg_on",
        "outcome": "answered",
        "route": ("rag", "kg"),
        "evidence_hit": True,
        "answer_hit": True,
        "error": None,
        "citations": ("c1", "operates_in_sector"),
        "answer": "Información Technology",
        "kg_relations": ("operates_in_sector",),
        "attempts": 2,
        "kg_facts": (FACT,),
        "citation_texts": ("passage", FACT),
        "question": "Which sector does Apple Inc. operate in?",
        "head": "Apple Inc.",
        "ticker": "AAPL",
        "gold": ("Information Technology",),
        "latency_ms": 1234,
        "evidence": (
            Record("rag", "c1", "AAPL", "passage"),
            Record("kg", "operates_in_sector", None, FACT),
        ),
        "citation_sources": ("rag", "kg"),
        "citation_tickers": ("AAPL", None),
        "lenient_evidence_hit": True,
        "lenient_answer_hit": False,
        "previous": dict(PREVIOUS),
    }
    return Outcome(**{**fields, **changes})


def old_line(**changes) -> dict:
    """A line written before the new keys existed: the first fifteen keys only."""
    line = json.loads(outcome_line("retrieval", full_outcome(citations=(), citation_texts=())))
    return {**{key: line[key] for key in OLD_KEYS}, **changes}


def test_new_keys_follow_the_old_ones_and_carry_the_stored_values() -> None:
    """Catches a line that reorders or renames the old keys, appends the new keys in another
    order, writes the evidence records as lists, or drops a new field."""
    got = json.loads(outcome_line("live", full_outcome()))
    assert list(got)[:15] == OLD_KEYS
    assert list(got)[15:] == NEW_KEYS
    assert got["question"] == "Which sector does Apple Inc. operate in?"
    assert (got["head"], got["ticker"]) == ("Apple Inc.", "AAPL")
    assert got["gold"] == ["Information Technology"]
    assert got["latency_ms"] == 1234
    assert got["citation_sources"] == ["rag", "kg"]
    assert got["citation_tickers"] == ["AAPL", None]
    first = {"source": "rag", "name": "c1", "ticker": "AAPL", "text": "passage"}
    assert got["evidence"][0] == first
    assert list(got["evidence"][1]) == ["source", "name", "ticker", "text"]
    assert (got["lenient_evidence_hit"], got["lenient_answer_hit"]) == (True, False)
    assert got["previous"] == PREVIOUS


def test_a_line_read_back_gives_the_same_level_and_outcome() -> None:
    """Catches a reader that turns tuples into lists, loses a new field, or reads the level or
    the arm from the wrong key."""
    row = full_outcome()
    assert outcome_io.outcome_from_line(json.loads(outcome_line("live", row))) == ("live", row)


def test_an_old_line_without_the_new_keys_reads_with_empty_defaults() -> None:
    """Catches a reader that raises KeyError on a line written before the new keys, or fills a
    default other than empty / None / False."""
    level, row = outcome_io.outcome_from_line(old_line())
    assert level == "retrieval"
    assert (row.question, row.head, row.ticker, row.gold) == ("", "", None, ())
    assert (row.latency_ms, row.evidence) == (None, ())
    assert (row.citation_sources, row.citation_tickers) == ((), ())
    assert (row.lenient_evidence_hit, row.lenient_answer_hit, row.previous) == (False, False, None)
    assert (row.question_id, row.config, row.evidence_hit) == (
        "operates_in_sector:AAPL:0",
        "kg_on",
        True,
    )


def test_run_path_is_the_outcomes_path_with_run_json() -> None:
    """Catches a run file that replaces the whole name, appends to it, or lands in another
    folder."""
    assert outcome_io.run_path(Path("d") / "o.jsonl") == Path("d") / "o.run.json"
    assert outcome_io.run_path(Path("d") / "x.v2.jsonl") == Path("d") / "x.v2.run.json"


def test_run_file_is_utf8_with_one_space_indent_and_unix_line_ends(tmp_path) -> None:
    """Catches another indent, a missing final newline, CRLF line ends, or a non-UTF-8 file."""
    path = tmp_path / "o.run.json"
    run = {"retrieval": {"date": "2026-11-26", "code_version": "é"}, "live": None}
    outcome_io.write_run(path, run)
    data = path.read_bytes()
    assert b"\r" not in data
    assert data.decode("utf-8") == (
        '{\n "retrieval": {\n  "date": "2026-11-26",\n  "code_version": "é"\n },\n'
        ' "live": null\n}\n'
    )
    assert outcome_io.read_run(path) == run


def write_lines(path, rows) -> None:
    text = "".join(outcome_line(level, row) + "\n" for level, row in rows)
    path.write_text(text, encoding="utf-8", newline="\n")


def test_previous_is_taken_by_level_question_and_arm_and_holds_five_fields(tmp_path) -> None:
    """Catches a lookup keyed without the level or the arm (a live line or the other arm would
    give previous), a previous with other fields, or a miss that is not None."""
    earlier = tmp_path / "earlier.jsonl"
    asked = full_outcome(route=("rag",), kg_relations=("a", "b"), evidence_hit=True)
    write_lines(earlier, [("retrieval", asked), ("live", full_outcome(question_id="q:L:0"))])
    lookup = outcome_io.previous_lookup(earlier)
    same = outcome_io.with_previous("retrieval", full_outcome(previous=None), lookup)
    assert same.previous == {
        "outcome": "answered",
        "route": ["rag"],
        "kg_relations": ["a", "b"],
        "evidence_hit": True,
        "answer_hit": True,
    }
    other_arm = full_outcome(config="kg_off", previous=dict(PREVIOUS))
    assert outcome_io.with_previous("retrieval", other_arm, lookup).previous is None
    other_level = full_outcome(question_id="q:L:0", previous=dict(PREVIOUS))
    assert outcome_io.with_previous("retrieval", other_level, lookup).previous is None


def test_previous_file_may_hold_lines_without_the_new_keys(tmp_path) -> None:
    """Catches a --previous reader that demands the new keys of every line."""
    earlier = tmp_path / "earlier.jsonl"
    earlier.write_text(json.dumps(old_line()) + "\n", encoding="utf-8", newline="\n")
    lookup = outcome_io.previous_lookup(earlier)
    assert lookup[("retrieval", "operates_in_sector:AAPL:0", "kg_on")]["evidence_hit"] is True


@pytest.mark.parametrize("content", ["not json\n", "[1]\n", '{"level": "live"}\n'])
def test_a_bad_outcomes_file_is_one_friendly_value_error(tmp_path, content) -> None:
    """Catches a reader that lets a JSON, type or key error out as a traceback."""
    path = tmp_path / "o.jsonl"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match="cannot be read") as caught:
        outcome_io.read_outcomes(path)
    assert "\n" not in str(caught.value)


def full_line(**changes) -> dict:
    return {**json.loads(outcome_line("live", full_outcome())), **changes}


PREV = {
    "outcome": "answered",
    "route": ["rag"],
    "kg_relations": [],
    "evidence_hit": True,
    "answer_hit": False,
}
BAD_LINES = [
    {"previous": "x"},
    {"previous": [1]},
    {"previous": {**PREV, "route": 5}},
    {"previous": {**PREV, "route": [1]}},
    {"previous": {**PREV, "kg_relations": [[1]]}},
    {"previous": {**PREV, "outcome": None}},
    {"previous": {**PREV, "answer_hit": 1}},
    {"previous": {k: v for k, v in PREV.items() if k != "evidence_hit"}},
    {"question_id": "x"},
    {"question_id": "a:b:c"},
    {"question_id": "a:"},
    {"question_id": "a:1x"},
    {"attempts": "2"},
    {"attempts": True},
    {"attempts": None},
    {"latency_ms": "5"},
    {"latency_ms": True},
    {"evidence_hit": 1},
    {"answer_hit": "yes"},
    {"lenient_evidence_hit": None},
    {"lenient_answer_hit": 0},
    {"route": "rag"},
    {"route": [1]},
    {"kg_relations": None},
    {"kg_facts": [None]},
    {"gold": "Information Technology"},
    {"citations": "c1"},
    {"citation_texts": [3, 4]},
    {"citation_sources": ["rag"]},
    {"citation_tickers": ["AAPL", None, "X"]},
    {"citation_tickers": [1, None]},
    {"evidence": "x"},
    {"evidence": [3]},
    {"evidence": [{"source": "rag", "name": "c", "text": 1}]},
    {"evidence": [{"source": "rag", "name": "c", "ticker": 5, "text": "t"}]},
    {"evidence": [{"source": "rag", "name": "c"}]},
]


@pytest.mark.parametrize("changes", BAD_LINES, ids=lambda c: next(iter(c)) + str(c)[-12:])
def test_a_stored_value_of_the_wrong_type_is_one_friendly_value_error(tmp_path, changes) -> None:
    """Catches a reader that lets a wrongly typed stored value become a traceback (a string
    split into letters, a bool taken for an int, a citation list shorter than the others)."""
    path = tmp_path / "o.jsonl"
    path.write_text(json.dumps(full_line(**changes)) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="cannot be read") as caught:
        outcome_io.read_outcomes(path)
    assert "\n" not in str(caught.value)


def test_older_citation_lists_are_padded_only_when_their_keys_are_absent(tmp_path) -> None:
    """Catches a reader that rejects an older line with citations but no source keys."""
    line = old_line(citations=["c1", "c2"], citation_texts=["a"])
    level, row = outcome_io.outcome_from_line(line)
    assert (row.citation_texts, row.citation_sources) == (("a", ""), ("", ""))
    assert row.citation_tickers == (None, None)


def test_an_older_line_with_more_cited_texts_than_citations_is_one_friendly_error(
    tmp_path,
) -> None:
    """Catches padding that lets an older line keep a text no citation has, which ends later
    in Python's own zip message instead of one friendly line."""
    path = tmp_path / "o.jsonl"
    line = old_line(citations=["c1"], citation_texts=["a", "b"])
    path.write_text(json.dumps(line) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="cannot be read"):
        outcome_io.read_outcomes(path)


@pytest.mark.parametrize(
    "run",
    [
        {"retrieval": {"control": {"a": [1]}}},
        {"retrieval": {"control": {"a": [1, "2"]}}},
        {"retrieval": {"control": {"a": [True, 2]}}},
        {"retrieval": {"control": {"a": 3}}},
        {"retrieval": {"control": [1, 2]}},
        {"retrieval": [1]},
        {"live": "x"},
    ],
)
def test_a_run_file_with_wrongly_typed_values_is_one_friendly_value_error(tmp_path, run) -> None:
    """Catches a run file whose section or control pair has the wrong type reaching the report."""
    path = tmp_path / "o.run.json"
    path.write_text(json.dumps(run), encoding="utf-8")
    with pytest.raises(ValueError, match="cannot be read") as caught:
        outcome_io.read_run(path)
    assert "\n" not in str(caught.value)
