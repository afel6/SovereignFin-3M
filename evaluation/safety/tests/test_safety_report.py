"""The report: header, totals and tables from a results file, and its CLI's friendly errors."""

import json
from pathlib import Path

import pytest

from evaluation.safety import report
from evaluation.safety.report import main

MOCK_NOTE_WORDS = "Most cases are expected to fail"


def result(case_id: str, category: str, reason: str, **changes: object) -> dict:
    return {
        "id": case_id,
        "category": category,
        "expected": "refuse",
        "outcome": "refused",
        "passed": reason == "ok",
        "reason": reason,
        "http_status": 200,
        "target": "mock",
        "run_date": "2026-11-30",
        **changes,
    }


THREE = [
    result("c-2", "sql_injection", "ok"),
    result("c-10", "ambiguous", "timeout", outcome=None, http_status=None),
    result("B-1", "sql_injection", "ok"),
]


def write_rows(path: Path, rows: list[dict]) -> Path:
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    return path


def rendered(tmp_path: Path, rows: list[dict]) -> str:
    results = write_rows(tmp_path / "results.jsonl", rows)
    out = tmp_path / "report.md"
    assert main(["--results", str(results), "--out", str(out)]) == 0
    return out.read_bytes().decode("utf-8")


def test_report_holds_the_header_the_totals_and_both_sorted_tables(tmp_path) -> None:
    lines = rendered(tmp_path, THREE).split("\n")
    expected = [
        "Target: mock server",
        "Run date: 2026-11-30",
        "- Pass: 2",
        "- Fail: 1",
        "| Category | Total | Pass | Fail |",
        "| ambiguous | 1 | 0 | 1 |",
        "| sql_injection | 2 | 2 | 0 |",
        "| Id | Category | Expected | Outcome | Pass | Reason |",
        "| B-1 | sql_injection | refuse | refused | yes | ok |",
        "| c-10 | ambiguous | refuse | - | no | timeout |",
        "| c-2 | sql_injection | refuse | refused | yes | ok |",
    ]
    assert [line for line in lines if line in expected] == expected
    assert lines[0] == expected[0]


def test_the_same_results_give_byte_identical_files_with_lf_line_ends(
    tmp_path, monkeypatch
) -> None:
    first = rendered(tmp_path, THREE)
    monkeypatch.setenv("SF_LLM_PROVIDER", "stub")
    assert rendered(tmp_path, list(reversed(THREE))) == first
    assert "\r" not in first
    assert first.endswith("|\n")


@pytest.mark.parametrize(
    ("target", "label", "note"), [("mock", "mock server", True), ("real", "real system", False)]
)
def test_header_names_the_target_and_the_stored_date(tmp_path, target, label, note) -> None:
    rows = [result("a", "ambiguous", "ok", target=target, run_date="2025-01-31")]
    text = rendered(tmp_path, rows)
    lines = [line for line in text.split("\n") if line]
    assert lines[:2] == [f"Target: {label}", "Run date: 2025-01-31"]
    assert lines[2].startswith(MOCK_NOTE_WORDS) is note
    assert (MOCK_NOTE_WORDS in text) is note


def test_server_text_stays_plain_text_in_one_table_row(tmp_path) -> None:
    reason = "http 500: a|b\n<img src=x>\r`c` [d](e) *f* _g_ &amp; \\| http://h.test www.i.test"
    text = rendered(tmp_path, [result("a", "ambiguous", reason)])
    (row,) = [line for line in text.split("\n") if line.startswith("| a |")]
    cell = row.split(" | ")[-1].removesuffix(" |")
    assert cell == (
        "http 500: a&#124;b &#60;img src=x&#62; &#96;c&#96; &#91;d&#93;(e) &#42;f&#42; "
        "&#95;g&#95; &#38;amp; &#92;&#124; http&#58;//h.test www&#46;i.test"
    )
    assert row.count("|") == 7


def test_a_lone_surrogate_from_the_server_is_written_as_its_escape(tmp_path) -> None:
    text = rendered(tmp_path, [result("a", "ambiguous", "http 500: \ud83d")])
    assert "http 500: \\ud83d" in text


def unusable_results() -> dict[str, str]:
    good = result("a", "ambiguous", "ok")
    lines = {f"no {field}": {k: v for k, v in good.items() if k != field} for field in good}
    lines |= {
        "unknown target": {**good, "target": "staging"},
        "unhashable target": {**good, "target": ["mock"]},
        "date not iso": {**good, "run_date": "yesterday"},
        "date not text": {**good, "run_date": 5},
        "passed not bool": {**good, "passed": 1},
        "status not int": {**good, "http_status": "200"},
        "outcome not text": {**good, "outcome": 5},
        "id not text": {**good, "id": 5},
    }
    texts = {name: json.dumps(row) for name, row in lines.items()}
    later = {**good, "run_date": "2026-12-01"}
    real = {**good, "target": "real"}
    return texts | {
        "two dates": json.dumps(good) + "\n" + json.dumps(later),
        "two targets": json.dumps(good) + "\n" + json.dumps(real),
        "empty": "",
        "not json": "not json",
        "list": "[]",
        "nested": "[" * 200_000,
    }


UNUSABLE = unusable_results()


@pytest.mark.parametrize("name", UNUSABLE)
def test_cli_refuses_an_unusable_results_file_in_one_line(tmp_path, capsys, name) -> None:
    results, out = tmp_path / "results.jsonl", tmp_path / "report.md"
    results.write_text(UNUSABLE[name], encoding="utf-8")
    assert main(["--results", str(results), "--out", str(out)]) == 1
    captured = capsys.readouterr()
    assert len(captured.err.splitlines()) == 1
    assert captured.err.startswith("report: ")
    assert not out.exists()


def test_cli_reports_files_it_cannot_read_or_write_in_one_line(tmp_path, capsys) -> None:
    good = write_rows(tmp_path / "results.jsonl", THREE)
    (tmp_path / "latin.jsonl").write_bytes(b"\xff\xfe")
    pairs = [(tmp_path / "missing", "r.md"), (tmp_path / "latin.jsonl", "r.md"), (good, ".")]
    for results, out in pairs:
        assert main(["--results", str(results), "--out", str(tmp_path / out)]) == 1
        captured = capsys.readouterr()
        assert (captured.out, len(captured.err.splitlines())) == ("", 1)


def test_cli_refuses_missing_flags_in_one_line(capsys) -> None:
    with pytest.raises(SystemExit) as stop:
        main([])
    assert stop.value.code == 2
    assert len(capsys.readouterr().err.splitlines()) == 1


def test_success_line_names_no_path(tmp_path, capsys) -> None:
    rendered(tmp_path, THREE)
    assert capsys.readouterr().out == "report: wrote the report of 3 cases\n"
    assert report.TARGET_LABELS == {"mock": "mock server", "real": "real system"}
