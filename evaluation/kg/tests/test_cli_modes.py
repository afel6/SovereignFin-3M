"""Command line modes: --keep-live, --render, --previous and the run file."""

import json
import re
from datetime import datetime

import pytest

from evaluation.kg import __main__ as cli
from evaluation.kg import harness, outcome_io
from evaluation.kg.report import outcome_line
from evaluation.kg.scoring import Record
from evaluation.kg.tests.test_cli import (  # noqa: F401
    canned_retrieval,
    make_outcomes,
    offline_control,
    read_lines,
    run_live_stub,
    write_triples,
)
from orchestrator import llm

FACT_TEXT = "Apple Inc. is classified as Information Technology."
STORED_PREVIOUS = {
    "outcome": "answered",
    "route": ["rag"],
    "kg_relations": [],
    "evidence_hit": False,
    "answer_hit": False,
}
OLD_RUN = {
    "retrieval": {
        "date": "2026-11-01",
        "started": "08:00",
        "ended": "08:10",
        "code_version": "old-retrieval",
        "split": "test",
        "questions": 9,
        "control": {},
        "all_evidence": True,
    },
    "live": {
        "date": "2026-11-02",
        "started": "09:00",
        "ended": "09:30",
        "code_version": "old-live",
        "calls_used": 8,
        "max_calls": 80,
        "pace_s": 3.0,
        "all_evidence": False,
    },
}


def sector_live(arm, *, truth_hit, previous=None):
    """A live line for Apple whose stored flags are the opposite of what its record gives:
    a cited passage of AAPL naming the sector (truth_hit) or one of MSFT (not a hit)."""
    ticker = "AAPL" if truth_hit else "MSFT"
    return harness.Outcome(
        "operates_in_sector:AAPL:0",
        "operates_in_sector",
        arm,
        "answered",
        ("rag",),
        not truth_hit,
        not truth_hit,
        None,
        citations=("c1",),
        answer="Apple Inc. is in Information Technology.",
        citation_texts=(FACT_TEXT,),
        question="Which sector does Apple Inc. operate in?",
        head="Apple Inc.",
        ticker="AAPL",
        gold=("Information Technology",),
        latency_ms=700,
        evidence=(Record("rag", "c1", ticker, FACT_TEXT),),
        citation_sources=("rag",),
        citation_tickers=(ticker,),
        previous=previous,
    )


def write_earlier(path, run=OLD_RUN, extra=()):
    """An outcomes file: one old retrieval line, then the live lines kg_off first (file order)."""
    rows = [
        ("retrieval", make_outcomes("supplied_by:OLD:0")[0]),
        ("live", sector_live("kg_off", truth_hit=False, previous=STORED_PREVIOUS)),
        ("live", sector_live("kg_on", truth_hit=True, previous=STORED_PREVIOUS)),
        *extra,
    ]
    text = "".join(outcome_line(level, row) + "\n" for level, row in rows)
    path.write_text(text, encoding="utf-8", newline="\n")
    if run is not None:
        outcome_io.write_run(outcome_io.run_path(path), run)


def argv(tmp_path, *flags):
    return [
        "--kg-dir",
        str(tmp_path),
        "--out",
        str(tmp_path / "out.md"),
        "--outcomes",
        str(tmp_path / "o.jsonl"),
        *flags,
    ]


def snapshot(tmp_path):
    return {p.name: p.read_bytes() for p in tmp_path.iterdir() if p.is_file()}


def spy_asks(monkeypatch):
    asked = []

    def retrieval(graphs, questions, on_outcome=None):
        asked.append(len(questions))
        rows = make_outcomes("supplied_by:NEW:0")
        for row in rows:
            on_outcome(row)
        return rows

    monkeypatch.setattr(harness, "run_retrieval", retrieval)
    monkeypatch.setattr(harness, "run_live", lambda *a, **k: asked.append("live") or ([], 0))
    return asked


def test_keep_live_with_live_is_refused_before_anything_is_read_or_written(
    tmp_path, monkeypatch, capsys
) -> None:
    """Catches a run that checks the API key first (another message), starts the retrieval
    level, or touches the outcomes, run or report file before refusing."""
    monkeypatch.delenv("SF_LLM_PROVIDER", raising=False)
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    write_triples(tmp_path)
    write_earlier(tmp_path / "o.jsonl")
    before = snapshot(tmp_path)
    asked = spy_asks(monkeypatch)
    code = cli.main(argv(tmp_path, "--keep-live", "--live", "1"))
    assert code == 1
    assert capsys.readouterr().err == "--keep-live and --live cannot be used together.\n"
    assert snapshot(tmp_path) == before
    assert asked == []


def broken(tmp_path, kind):
    path = tmp_path / "o.jsonl"
    run_file = outcome_io.run_path(path)
    if kind == "no outcomes":
        write_earlier(path)
        path.unlink()
    elif kind == "bad outcomes":
        write_earlier(path)
        path.write_text("not json\n", encoding="utf-8")
    elif kind == "no run file":
        write_earlier(path, run=None)
    elif kind == "bad run file":
        write_earlier(path)
        run_file.write_text("{", encoding="utf-8")
    else:
        write_earlier(path, run={**OLD_RUN, "live": None})


KINDS = ["no outcomes", "bad outcomes", "no run file", "bad run file", "no live section"]


@pytest.mark.parametrize("kind", KINDS)
def test_keep_live_without_a_readable_live_run_is_one_line_and_writes_nothing(
    tmp_path, monkeypatch, capsys, kind
) -> None:
    """Catches a --keep-live that truncates the outcomes file before reading it, runs the
    retrieval level first, writes a report, or ends in a traceback or several lines."""
    write_triples(tmp_path)
    broken(tmp_path, kind)
    before = snapshot(tmp_path)
    asked = spy_asks(monkeypatch)
    code = cli.main(argv(tmp_path, "--keep-live"))
    assert code == 1
    assert len(capsys.readouterr().err.strip().splitlines()) == 1
    assert snapshot(tmp_path) == before
    assert asked == []


def test_keep_live_writes_retrieval_then_the_kept_live_lines_rescored(
    tmp_path, monkeypatch
) -> None:
    """Catches kept lines whose stale flags are copied instead of rescored, live lines written
    first or sorted, the old retrieval line kept, a stored previous replaced by --previous, or a
    run file that loses the live section or keeps the old retrieval section."""
    write_triples(tmp_path)
    path = tmp_path / "o.jsonl"
    write_earlier(path)
    other = tmp_path / "other.jsonl"
    changed = sector_live("kg_on", truth_hit=True)
    changed = harness.dataclasses.replace(changed, outcome="not_found", route=("sql",))
    other.write_text(outcome_line("live", changed) + "\n", encoding="utf-8", newline="\n")
    asked = spy_asks(monkeypatch)
    monkeypatch.setattr(cli.runner, "code_version", lambda: "new-code")
    assert cli.main(argv(tmp_path, "--keep-live", "--previous", str(other))) == 0
    lines = read_lines(path)
    assert [(row["level"], row["question_id"], row["arm"]) for row in lines] == [
        ("retrieval", "supplied_by:NEW:0", "kg_on"),
        ("retrieval", "supplied_by:NEW:0", "kg_off"),
        ("live", "operates_in_sector:AAPL:0", "kg_off"),
        ("live", "operates_in_sector:AAPL:0", "kg_on"),
    ]
    off, on = lines[2], lines[3]
    assert (off["evidence_hit"], off["answer_hit"]) == (False, False)
    assert (on["evidence_hit"], on["answer_hit"]) == (True, True)
    assert on["lenient_answer_hit"] is True
    assert on["previous"] == STORED_PREVIOUS
    assert lines[0]["previous"] is None
    run = json.loads(outcome_io.run_path(path).read_text(encoding="utf-8"))
    assert run["live"] == OLD_RUN["live"]
    assert run["retrieval"]["code_version"] == "new-code"
    assert run["retrieval"]["questions"] == asked[0]
    text = (tmp_path / "out.md").read_text(encoding="utf-8")
    assert "- Code: retrieval level new-code; live level old-live" in text
    assert "- Live sample: operates_in_sector:AAPL:0" in text
    rows = [r.split("|") for r in text.splitlines() if r.startswith("| all |")]
    assert "1/1 (100.0%)" in rows[-1][5]
    assert "0/1 (0.0%)" in rows[-1][6]


def test_previous_may_be_the_outcomes_file_that_is_about_to_be_rewritten(
    tmp_path, monkeypatch
) -> None:
    """Catches a --previous file read lazily or after the outcomes file is opened for writing
    (it would then read an empty or half-written file)."""
    write_triples(tmp_path)
    path = tmp_path / "o.jsonl"
    old = make_outcomes("supplied_by:NEW:0")[0]
    old = harness.dataclasses.replace(old, outcome="not_found", route=("rag",), evidence_hit=False)
    path.write_text(outcome_line("retrieval", old) + "\n", encoding="utf-8", newline="\n")
    spy_asks(monkeypatch)
    assert cli.main(argv(tmp_path, "--previous", str(path))) == 0
    first = read_lines(path)[0]
    assert first["previous"] == {
        "outcome": "not_found",
        "route": ["rag"],
        "kg_relations": [],
        "evidence_hit": False,
        "answer_hit": False,
    }


def test_previous_attaches_by_level_question_and_arm_only(tmp_path, monkeypatch) -> None:
    """Catches a --previous match on the question alone, on the arm alone, or across levels,
    and a --previous reader that needs the new keys in an older file."""
    write_triples(tmp_path)
    earlier = tmp_path / "earlier.jsonl"
    kept = make_outcomes("supplied_by:NEW:0", "supplied_by:NEW:1")
    old_style = []
    for level, row in (("retrieval", kept[0]), ("live", kept[2])):
        line = json.loads(outcome_line(level, row))
        old_style.append(json.dumps({key: line[key] for key in list(line)[:15]}))
    earlier.write_text("\n".join(old_style) + "\n", encoding="utf-8", newline="\n")

    def retrieval(graphs, questions, on_outcome=None):
        rows = make_outcomes("supplied_by:NEW:0", "supplied_by:NEW:1", "supplied_by:NEW:2")
        for row in rows:
            on_outcome(row)
        return rows

    monkeypatch.setattr(harness, "run_retrieval", retrieval)
    path = tmp_path / "o.jsonl"
    assert cli.main(argv(tmp_path, "--previous", str(earlier))) == 0
    got = {(r["question_id"], r["arm"]): r["previous"] for r in read_lines(path)}
    assert got[("supplied_by:NEW:0", "kg_on")] == {
        "outcome": "answered",
        "route": ["rag", "kg"],
        "kg_relations": [],
        "evidence_hit": True,
        "answer_hit": False,
    }
    assert got[("supplied_by:NEW:0", "kg_off")] is None
    assert got[("supplied_by:NEW:1", "kg_on")] is None
    assert got[("supplied_by:NEW:1", "kg_off")] is None


def test_unreadable_previous_stops_before_the_outcomes_file_is_touched(
    tmp_path, monkeypatch, capsys
) -> None:
    """Catches a --previous file opened after the outcomes file is truncated, or a failure that
    is not one stderr line."""
    write_triples(tmp_path)
    path = tmp_path / "o.jsonl"
    path.write_bytes(b"old\n")
    asked = spy_asks(monkeypatch)
    code = cli.main(argv(tmp_path, "--previous", str(tmp_path / "missing.jsonl")))
    assert code == 1
    assert len(capsys.readouterr().err.strip().splitlines()) == 1
    assert path.read_bytes() == b"old\n"
    assert not (tmp_path / "out.md").exists()
    assert asked == []


def test_render_writes_only_the_report_and_scores_lines_as_they_are_now(
    tmp_path, monkeypatch, capsys
) -> None:
    """Catches a --render that asks, builds the index, rewrites the outcomes or run file, or
    reports the stored (stale) flags instead of rescored ones."""
    path = tmp_path / "o.jsonl"
    write_earlier(path)
    before = snapshot(tmp_path)
    asked = spy_asks(monkeypatch)
    missing_dir = tmp_path / "no-kg-here"
    code = cli.main(
        [
            "--render",
            "--out",
            str(tmp_path / "out.md"),
            "--outcomes",
            str(path),
            "--kg-dir",
            str(missing_dir),
        ]
    )
    assert code == 0
    assert asked == []
    after = snapshot(tmp_path)
    assert after.pop("out.md")
    assert after == before
    assert not missing_dir.exists()
    text = (tmp_path / "out.md").read_text(encoding="utf-8")
    assert "- Live sample: operates_in_sector:AAPL:0" in text
    live = text.split("## End to end", 1)[1]
    row = next(r for r in live.splitlines() if r.startswith("| operates_in_sector |"))
    assert row.split(" | ")[4:6] == ["1/1 (100.0%)", "0/1 (0.0%)"]
    assert "answer hit" in capsys.readouterr().out


@pytest.mark.parametrize(
    "flags", [["--live", "1"], ["--keep-live"], ["--live", "2", "--keep-live"]]
)
def test_render_cannot_be_combined_with_live_or_keep_live(
    tmp_path, monkeypatch, capsys, flags
) -> None:
    """Catches a --render that is run anyway (or that asks) when combined with --live or
    --keep-live, and one that writes the report before refusing."""
    path = tmp_path / "o.jsonl"
    write_earlier(path)
    monkeypatch.setattr(cli.llm, "ensure_configured", lambda mode: None)
    before = snapshot(tmp_path)
    asked = spy_asks(monkeypatch)
    code = cli.main(argv(tmp_path, "--render", *flags))
    assert code == 1
    assert len(capsys.readouterr().err.strip().splitlines()) == 1
    assert snapshot(tmp_path) == before
    assert asked == []


def test_render_without_a_run_file_is_one_line_and_writes_nothing(tmp_path, capsys) -> None:
    """Catches a --render that invents a run file's content or writes a report without it."""
    path = tmp_path / "o.jsonl"
    write_earlier(path, run=None)
    code = cli.main(argv(tmp_path, "--render"))
    assert code == 1
    assert len(capsys.readouterr().err.strip().splitlines()) == 1
    assert not (tmp_path / "out.md").exists()


class Clock:
    """A stand-in for datetime: each reading is one minute later; records the zone asked for."""

    def __init__(self) -> None:
        self.readings = 0
        self.zones: list = []

    def now(self, zone=None):
        self.zones.append(zone)
        self.readings += 1
        return datetime(2026, 11, 26, 9, self.readings - 1, tzinfo=zone)


def test_default_run_writes_the_run_file_next_to_the_outcomes_file(tmp_path, monkeypatch) -> None:
    """Catches a run file elsewhere or under another name, times in local time or not 'HH:MM',
    a started time taken after the level's first ask, a missing live null, or another layout."""
    write_triples(tmp_path)
    clock = Clock()
    monkeypatch.setattr(cli, "datetime", clock)
    monkeypatch.setattr(cli.runner, "code_version", lambda: "abc1234")
    readings_at_ask = []

    def retrieval(graphs, questions, on_outcome=None):
        readings_at_ask.append(clock.readings)
        readings_at_ask.append(len(questions))
        return []

    monkeypatch.setattr(harness, "run_retrieval", retrieval)
    assert cli.main(argv(tmp_path)) == 0
    raw = (tmp_path / "o.run.json").read_bytes()
    assert raw.endswith(b"}\n")
    assert b"\r" not in raw
    assert raw.startswith(b'{\n "retrieval": {\n  "date": "2026-11-26",\n')
    run = json.loads(raw)
    assert list(run) == ["retrieval", "live"]
    assert run["live"] is None
    assert set(clock.zones) == {cli.UTC}
    section = run["retrieval"]
    assert re.fullmatch(r"\d\d:\d\d", section["started"])
    assert (section["started"], section["ended"]) == ("09:00", "09:01")
    assert readings_at_ask[0] == 1
    assert section["code_version"] == "abc1234"
    assert section["split"] == "test"
    assert section["questions"] == readings_at_ask[1]
    assert section["control"] == {}
    assert section["all_evidence"] is True
    assert sorted(p.name for p in tmp_path.iterdir() if p.name.endswith(".tmp")) == []


def test_live_run_writes_the_live_section_with_calls_pace_and_times(tmp_path, monkeypatch) -> None:
    """Catches a live section that is null, lacks the calls used, budget or pace, reuses the
    retrieval times, or records the pace as text."""
    write_triples(tmp_path)
    clock = Clock()
    monkeypatch.setattr(cli, "datetime", clock)
    monkeypatch.setattr(cli.runner, "code_version", lambda: "abc1234")
    monkeypatch.setattr(harness, "run_retrieval", canned_retrieval([]))
    monkeypatch.setattr(harness, "run_live", run_live_stub([]))
    monkeypatch.setattr(llm, "ensure_configured", lambda mode: None)
    flags = ["--live", "1", "--pace", "0", "--max-calls", "20"]
    assert cli.main(argv(tmp_path, *flags)) == 0
    run = json.loads((tmp_path / "o.run.json").read_text(encoding="utf-8"))
    live = run["live"]
    assert live["calls_used"] == 4
    assert (live["max_calls"], live["pace_s"]) == (20, 0.0)
    assert isinstance(live["pace_s"], float)
    assert live["code_version"] == "abc1234"
    assert (live["started"], live["ended"]) == ("09:02", "09:03")
    assert live["all_evidence"] is True


def test_render_with_a_wrongly_typed_stored_value_is_one_line_and_writes_nothing(
    tmp_path, capsys
) -> None:
    """Catches a --render that ends in a traceback on a stored value of the wrong type, in an
    outcomes line or in the run file."""
    path = tmp_path / "o.jsonl"
    write_earlier(path)
    lines = path.read_text(encoding="utf-8").splitlines()
    bad = {**json.loads(lines[0]), "attempts": "2", "previous": 5}
    path.write_text(json.dumps(bad) + "\n", encoding="utf-8", newline="\n")
    before = snapshot(tmp_path)
    assert cli.main(argv(tmp_path, "--render")) == 1
    assert len(capsys.readouterr().err.strip().splitlines()) == 1
    assert snapshot(tmp_path) == before
    write_earlier(path, run={**OLD_RUN, "retrieval": {"control": {"a": [1, "x"]}}})
    before = snapshot(tmp_path)
    assert cli.main(argv(tmp_path, "--render")) == 1
    err = capsys.readouterr().err
    assert err == outcome_io.RUN_UNREADABLE.format(name="o.run.json") + "\n"
    assert snapshot(tmp_path) == before


def test_render_without_a_retrieval_level_says_so_plainly(tmp_path, capsys) -> None:
    """Catches a --render on a run file with a null retrieval section that says the file
    cannot be read."""
    write_earlier(tmp_path / "o.jsonl", run={**OLD_RUN, "retrieval": None})
    before = snapshot(tmp_path)
    assert cli.main(argv(tmp_path, "--render")) == 1
    err = capsys.readouterr().err
    assert err == "The run file o.run.json has no retrieval level: run the comparison first.\n"
    assert snapshot(tmp_path) == before


def test_a_failed_run_keeps_the_earlier_outcomes_and_run_files(
    tmp_path, monkeypatch, capsys
) -> None:
    """Catches a run that truncates the outcomes file when it starts, or leaves its temporary
    files behind after a failure in the retrieval level."""
    write_triples(tmp_path)
    write_earlier(tmp_path / "o.jsonl")
    before = snapshot(tmp_path)

    def failing(graphs, questions, on_outcome=None):
        on_outcome(make_outcomes("supplied_by:NEW:0")[0])
        raise llm.LLMError("config", "The retrieval level failed.")

    monkeypatch.setattr(harness, "run_retrieval", failing)
    assert cli.main(argv(tmp_path, "--keep-live")) == 1
    assert capsys.readouterr().err == "The retrieval level failed.\n"
    assert snapshot(tmp_path) == before


BAD_STORED = [
    {"previous": {**STORED_PREVIOUS, "route": 5}},
    {"previous": {**STORED_PREVIOUS, "route": [1]}},
    {"previous": {**STORED_PREVIOUS, "kg_relations": [[1]]}},
    {"previous": {"outcome": "answered"}},
    {"question_id": "x"},
    {"question_id": "a:b:c"},
]


@pytest.mark.parametrize("changes", BAD_STORED, ids=lambda c: next(iter(c)) + str(c)[-14:])
def test_render_with_a_malformed_stored_row_is_one_line_and_writes_nothing(
    tmp_path, capsys, changes
) -> None:
    """Catches a --render that lets a TypeError or IndexError from a stored value reach the
    user as a traceback, or writes the report before it fails."""
    path = tmp_path / "o.jsonl"
    write_earlier(path)
    lines = path.read_text(encoding="utf-8").splitlines()
    bad = {**json.loads(lines[0]), **changes}
    path.write_text(json.dumps(bad) + "\n", encoding="utf-8", newline="\n")
    before = snapshot(tmp_path)
    assert cli.main(argv(tmp_path, "--render")) == 1
    err = capsys.readouterr().err
    assert err == outcome_io.OUTCOMES_UNREADABLE.format(name="o.jsonl") + "\n"
    assert snapshot(tmp_path) == before


def test_an_outcomes_path_that_is_a_directory_is_refused_before_any_ask(
    tmp_path, monkeypatch, capsys
) -> None:
    """Catches a run that builds the graphs and asks questions before finding that the
    outcomes path cannot be written."""
    write_triples(tmp_path)
    asked = spy_asks(monkeypatch)
    (tmp_path / "o.jsonl").mkdir()
    assert cli.main(argv(tmp_path)) == 1
    assert capsys.readouterr().err == cli.OUTCOMES_UNWRITABLE + "\n"
    assert asked == []
    assert not (tmp_path / "out.md").exists()


def test_an_outcomes_folder_that_cannot_be_made_is_refused_before_any_ask(
    tmp_path, monkeypatch, capsys
) -> None:
    """Catches a run whose outcomes folder sits under a plain file and is not refused up
    front."""
    write_triples(tmp_path)
    asked = spy_asks(monkeypatch)
    (tmp_path / "plain").write_text("x", encoding="utf-8")
    flags = ["--outcomes", str(tmp_path / "plain" / "sub" / "o.jsonl")]
    assert cli.main([*argv(tmp_path)[:4], *flags]) == 1
    assert capsys.readouterr().err == cli.OUTCOMES_UNWRITABLE + "\n"
    assert asked == []


def test_a_temp_file_that_cannot_be_removed_does_not_hide_the_run_error(
    tmp_path, monkeypatch, capsys
) -> None:
    """Catches a discard whose failing unlink replaces the error that ended the run."""
    write_triples(tmp_path)
    message = "The retrieval level failed."

    def failing(graphs, questions, on_outcome=None):
        on_outcome(make_outcomes("supplied_by:NEW:0")[0])
        raise llm.LLMError("config", message)

    def locked(self, missing_ok=False):
        raise PermissionError("locked")

    monkeypatch.setattr(harness, "run_retrieval", failing)
    monkeypatch.setattr(cli.Path, "unlink", locked)
    assert cli.main(argv(tmp_path)) == 1
    assert capsys.readouterr().err == message + "\n"
