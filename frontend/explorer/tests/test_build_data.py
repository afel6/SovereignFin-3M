"""Tests of the explorer build: determinism, failures, data mirrors its inputs."""

from __future__ import annotations

import ast
import csv
import dataclasses
import json
import re
import shutil
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import verify
from evaluation.kg import harness, outcome_io
from frontend.explorer import build_data
from frontend.explorer import items as explorer_items
from frontend.explorer.tests.conftest import data_line, read_csv, read_data

PAGE = build_data.PAGE
RunMain = Callable[[], tuple[int, str, str]]


def _page(root: Path) -> str:
    return (root / PAGE).read_text(encoding="utf-8")


def _items(data: dict[str, Any], origin: str) -> list[dict[str, Any]]:
    return [i for i in data["items"] if i["origin"] == origin]


def _sample_body(path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    sample = json.loads(path.read_text(encoding="utf-8"))
    return sample, json.loads(sample["body"])


def _jsonl(root: Path, rel: str) -> list[dict[str, Any]]:
    lines = (root / rel).read_text(encoding="utf-8").splitlines()
    return [json.loads(x) for x in lines if x.strip()]


def test_two_builds_give_same_bytes(root: Path) -> None:
    # catches a build that depends on dict/set order, clock or a random value
    text = _page(root)
    first = build_data.render(text, build_data.build(root))
    second = build_data.render(text, build_data.build(root))
    assert first == second


def test_committed_page_is_current(root: Path, page_text: str) -> None:
    # catches a committed page left stale after an input changed
    assert page_text == build_data.render(_page(root), build_data.build(root))


@pytest.mark.parametrize("rel", build_data.INPUTS)
def test_missing_input_is_one_friendly_line(root: Path, run_main: RunMain, rel: str) -> None:
    # catches a traceback, or a silent partial page, on a missing input
    target = root / rel
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink()
    before = None if rel == PAGE else _page(root)
    code, out, err = run_main()
    assert code == 1
    assert err == f"build_data: missing input {rel}\n"
    assert "Traceback" not in err
    assert out == ""
    if before is not None:
        assert _page(root) == before


def _damage_outcomes(root: Path) -> None:
    path = root / build_data.OUTCOMES
    path.write_text("not json\n" + path.read_text(encoding="utf-8"), encoding="utf-8")


def _damage_questions(root: Path) -> None:
    path = root / build_data.QUESTIONS
    text = path.read_text(encoding="utf-8").replace("id,kind,", "id,type,", 1)
    path.write_text(text, encoding="utf-8")


def _damage_gold_number(root: Path) -> None:
    path = root / build_data.QUESTIONS
    rows = read_csv(root, build_data.QUESTIONS)
    rows[0]["gold_number"] = "abc"
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _damage_kg_gold_not_json(root: Path) -> None:
    (root / build_data.KG_GOLD).write_text("not json", encoding="utf-8")


def _damage_kg_gold_no_sha(root: Path) -> None:
    path = root / build_data.KG_GOLD
    obj = json.loads(path.read_text(encoding="utf-8"))
    del obj["sha256"]
    path.write_text(json.dumps(obj), encoding="utf-8")


def _damage_sample(root: Path) -> None:
    path = next((root / build_data.SAMPLES).glob("*.json"))
    sample = json.loads(path.read_text(encoding="utf-8"))
    sample["body"] = "{not json"
    path.write_text(json.dumps(sample), encoding="utf-8")


@pytest.mark.parametrize(
    ("damage", "rel"),
    [
        (_damage_outcomes, build_data.OUTCOMES),
        (_damage_questions, build_data.QUESTIONS),
        (_damage_sample, build_data.SAMPLES),
        (_damage_gold_number, build_data.QUESTIONS),
        (_damage_kg_gold_not_json, build_data.KG_GOLD),
        (_damage_kg_gold_no_sha, build_data.KG_GOLD),
    ],
)
def test_damaged_input_is_one_friendly_line(
    root: Path, run_main: RunMain, damage: Callable[[Path], None], rel: str
) -> None:
    # catches a raw JSON/KeyError traceback instead of a friendly line
    damage(root)
    before = _page(root)
    code, out, err = run_main()
    assert (code, out) == (1, "")
    assert err == f"build_data: cannot read {rel}\n"
    assert _page(root) == before


def test_page_without_markers_names_the_page(root: Path, run_main: RunMain) -> None:
    # catches a build that appends to or overwrites a page that lacks the markers
    (root / PAGE).write_text("<title>x</title>\n", encoding="utf-8")
    code, out, err = run_main()
    assert (code, out) == (1, "")
    assert err.count("\n") == 1
    assert PAGE in err
    assert (root / PAGE).read_text(encoding="utf-8") == "<title>x</title>\n"


def test_claims_equal_verify_claims(page_data: dict[str, Any]) -> None:
    # catches claims retyped by hand or reordered instead of taken from verify.py
    expected = [(c.name, c.expected, c.source) for c in verify.CLAIMS]
    got = [(c["name"], c["value"], c["source"]) for c in page_data["claims"]]
    assert got == expected


# verify.py takes these over the questions.csv rows only, while runs.csv also holds the system
# asks of the two-source and held-out sets, so each label names the rows its value covers.
CORE_SCOPES = {
    "core.system.questions": "system questions of questions.csv",
    "core.system.p95_excl_429_s": "over the {system} system questions of questions.csv",
    "core.sql.system.citation_correct": "over the {sql} sql questions of questions.csv",
    "core.anomaly.system.citation_correct": "over the {anomaly} anomaly questions of questions.csv",
    "core.sql.system.p50_ms": "over the {sql} sql questions of questions.csv",
    "core.sql.system.p95_ms": "over the {sql} sql questions of questions.csv",
    "core.anomaly.system.p50_ms": "over the {anomaly} anomaly questions of questions.csv",
    "core.anomaly.system.p95_ms": "over the {anomaly} anomaly questions of questions.csv",
}


def test_core_labels_name_the_questions_csv_rows(page_data: dict[str, Any]) -> None:
    # catches a label such as 'All system questions p95' or 'SQL p50' that names every system
    # ask of runs.csv for a value verify.py takes over the questions of questions.csv
    questions = read_csv(build_data.ROOT, build_data.QUESTIONS)
    values = {c["name"]: c["value"] for c in page_data["claims"]}
    counts = {"system": values["core.system.questions"]}
    counts |= {k: str(sum(1 for q in questions if q["kind"] == k)) for k in ("sql", "anomaly")}
    labels = {c["name"]: c["label"].lower() for c in page_data["claims"]}
    wrong = [n for n, scope in CORE_SCOPES.items() if scope.format(**counts) not in labels[n]]
    assert wrong == []


def _first_group(rel: str, pattern: str) -> str:
    found = re.search(pattern, (build_data.ROOT / rel).read_text(encoding="utf-8"))
    assert found is not None
    return found.group(1)


def _levels(level: str) -> str:
    rows = _jsonl(build_data.ROOT, build_data.OUTCOMES)
    return str(len({r["question_id"] for r in rows if r["level"] == level}))


def test_sizes_equal_their_sources(page_data: dict[str, Any]) -> None:
    # catches a size typed in by hand or counted from the wrong file or column
    r = build_data.ROOT
    tickers = {x["ticker"] for x in read_csv(r, build_data.TICKERS)}
    expected = {
        build_data.TICKERS: [str(len(tickers))],
        build_data.CONTRACTS: [_first_group(build_data.CONTRACTS, r"(\d+) rows are kept")],
        build_data.RDL_RESULTS: [_first_group(build_data.RDL_RESULTS, r"\d+% of (\d+)\)")],
        build_data.KG_RESULTS: [_first_group(build_data.KG_RESULTS, r"of the (\d+) vendor names")],
        build_data.QUESTIONS: [str(len(read_csv(r, build_data.QUESTIONS)))],
        build_data.RUNS: [str(len({(x["id"], x["arm"]) for x in read_csv(r, build_data.RUNS)}))],
        build_data.OUTCOMES: [_levels("retrieval"), _levels("live")],
    }
    got: dict[str, list[str]] = defaultdict(list)
    for size in page_data["sizes"]:
        got[size["source"]].append(size["value"])
    assert dict(got) == expected


QUESTIONS_LABEL = "Core benchmark questions"
ANSWERS_LABEL = "Benchmark answers recorded (one per question and arm)"


def test_answer_size_counts_question_arm_pairs(root: Path, run_main: RunMain) -> None:
    # catches a size that counts run rows (a re-asked pair twice) or labels that name other units
    runs = read_csv(root, build_data.RUNS)
    with (root / build_data.RUNS).open("a", encoding="utf-8", newline="") as handle:
        csv.DictWriter(handle, fieldnames=list(runs[0])).writerow(runs[0])
    assert run_main()[0] == 0
    sizes = {s["source"]: s for s in read_data(_page(root))["sizes"]}
    pairs = {(r["id"], r["arm"]) for r in runs}
    assert sizes[build_data.RUNS] == {
        "label": ANSWERS_LABEL,
        "value": str(len(pairs)),
        "source": build_data.RUNS,
    }
    questions = read_csv(root, build_data.QUESTIONS)
    assert sizes[build_data.QUESTIONS]["label"] == QUESTIONS_LABEL
    assert sizes[build_data.QUESTIONS]["value"] == str(len(questions))


def test_recorded_commit_and_dates(page_data: dict[str, Any]) -> None:
    # catches a wrong commit, unsorted dates or a kg_gold block not taken from the file
    commit = next(c.expected for c in verify.CLAIMS if c.name == "core.code_version")
    runs = read_csv(build_data.ROOT, build_data.RUNS)
    dates = sorted({r["started_at"][:10] for r in runs})
    gold = json.loads((build_data.ROOT / build_data.KG_GOLD).read_text(encoding="utf-8"))
    kg_gold = {"source": gold["source"], "sha256": gold["sha256"]}
    assert page_data["recorded"] == {"commit": commit, "dates": dates, "kg_gold": kg_gold}


def test_benchmark_items_mirror_questions_and_runs(root: Path) -> None:
    # catches wrong kind counts, a first-row-wins pick, or wrong splitting of cited ids
    questions = read_csv(root, build_data.QUESTIONS)
    last = {(r["id"], r["arm"]): r for r in read_csv(root, build_data.RUNS)}
    items = {i["id"]: i for i in _items(build_data.build(root), "benchmark")}
    assert len(items) == len(questions) == 150
    kinds: dict[str, int] = defaultdict(int)
    for q in questions:
        kinds[q["kind"]] += 1
        item = items[q["id"]]
        assert item["gold_number"] == (q["gold_number"] or None)
        assert item["gold_ids"] == [x for x in q["gold_ids"].split(";") if x]
        arms = [a for a in ("system", "baseline") if (q["id"], a) in last]
        assert [a["arm"] for a in item["answers"]] == arms
        for ans in item["answers"]:
            row = last[(q["id"], ans["arm"])]
            assert (ans["answer"], ans["outcome"]) == (row["answer"], row["outcome"])
            cited = [x for x in row["cited_ids"].split(";") if x]
            assert [c["id"] for c in ans["citations"]] == cited
    assert dict(kinds) == {"tenk": 120, "sql": 15, "anomaly": 15}


def test_later_run_row_wins(root: Path, run_main: RunMain) -> None:
    # catches a build that keeps the first row of an (id, arm) pair
    victim = read_csv(root, build_data.RUNS)[0]
    with (root / build_data.RUNS).open("a", encoding="utf-8", newline="") as handle:
        later = {**victim, "answer": "LATER ANSWER TEXT"}
        csv.DictWriter(handle, fieldnames=list(victim)).writerow(later)
    assert run_main()[0] == 0
    items = {i["id"]: i for i in read_data(_page(root))["items"]}
    ans = [a for a in items[victim["id"]]["answers"] if a["arm"] == victim["arm"]]
    assert [a["answer"] for a in ans] == ["LATER ANSWER TEXT"]


def _template(root: Path, relation: str, index: int) -> str:
    tree = ast.parse((root / build_data.KG_QUESTIONS).read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and getattr(node.target, "id", "") == "TEMPLATES":
            assert node.value is not None
            return ast.literal_eval(node.value)[relation][index]
    raise AssertionError("no TEMPLATES")


def test_kg_items_mirror_outcomes(root: Path) -> None:
    # catches a retrieval-level question leaking in, wrong names, or unpaired citation texts
    live = [r for r in _jsonl(root, build_data.OUTCOMES) if r["level"] == "live"]
    names: dict[str, str] = {}
    for t in read_csv(root, build_data.TICKERS):
        names.setdefault(t["ticker"], t["company_name"])
    items = _items(build_data.build(root), "kg_live")
    assert {i["id"] for i in items} == {r["question_id"] for r in live}
    assert len(items) == 20
    for item in items:
        relation, rest = item["id"].split(":", 1)
        key, index = rest.rsplit(":", 1)
        want = _template(root, relation, int(index)).format(name=names[key])
        assert item["question"] == want
        assert [a["arm"] for a in item["answers"]] == ["kg_on", "kg_off"]
        for ans in item["answers"]:
            row = next(r for r in live if r["question_id"] == item["id"] and r["arm"] == ans["arm"])
            assert [c["id"] for c in ans["citations"]] == row["citations"]
            assert [c["text"] for c in ans["citations"]] == row["citation_texts"]
            assert ans["gold_hit"] == row["answer_hit"]


def test_reply_items_mirror_samples(root: Path) -> None:
    # catches sorted chart keys, wrong sample order or a changed answer/citation field
    paths = sorted((root / build_data.SAMPLES).glob("*.json"), key=lambda p: p.name)
    items = _items(build_data.build(root), "reply")
    assert [i["id"] for i in items] == [f"reply-{p.stem}" for p in paths]
    for item, path in zip(items, paths, strict=True):
        sample, body = _sample_body(path)
        ans = item["answers"][0]
        assert ans["answer"] == body["answer"]
        want = [{k: c[k] for k in ("id", "text", "source", "ticker")} for c in body["citations"]]
        assert ans["citations"] == want
        assert ans["chart"] == body["chart"]
        assert (item["recorded_at"], item["commit"]) == (sample["recorded_at"], sample["commit"])


def test_chart_key_order_survives_the_page(root: Path) -> None:
    # catches json.dumps(sort_keys=True) in render, which breaks the table column order
    data = read_data(build_data.render(_page(root), build_data.build(root)))
    paths = sorted((root / build_data.SAMPLES).glob("*.json"), key=lambda p: p.name)
    checked = 0
    for item, path in zip(_items(data, "reply"), paths, strict=True):
        chart = _sample_body(path)[1]["chart"]
        if chart is None:
            continue
        for got, exp in zip(item["answers"][0]["chart"]["data"], chart["data"], strict=True):
            assert list(got) == list(exp)
            checked += 1
    assert checked > 0


def test_limits_mirror_readme(root: Path) -> None:
    # catches leftover markdown or a wrong bullet count
    lines = (root / build_data.README).read_text(encoding="utf-8").splitlines()
    count = 0
    for line in lines[lines.index("### Known limitations") + 1 :]:
        if line.startswith("#"):
            break
        count += line.startswith("- ")
    limits = build_data.build(root)["limits"]
    assert len(limits) == count
    for lim in limits:
        assert lim["title"]
        for part in lim.values():
            assert "**" not in part
            assert "`" not in part


def test_item_order(root: Path) -> None:
    # catches a wrong group order of the items
    origins = [i["origin"] for i in build_data.build(root)["items"]]
    rank = {"reply": 0, "benchmark": 1, "kg_live": 2}
    assert origins == sorted(origins, key=rank.__getitem__)


def test_hostile_text_cannot_break_out_of_the_script(root: Path, run_main: RunMain) -> None:
    # catches a blob embedded without escaping < > and &
    hostile = "</script><script>alert(1)</script> <!-- end"
    path = next((root / build_data.SAMPLES).glob("*.json"))
    sample, body = _sample_body(path)
    body["answer"] = hostile
    sample["body"] = json.dumps(body)
    path.write_text(json.dumps(sample), encoding="utf-8")
    assert run_main()[0] == 0
    text = _page(root)
    line = data_line(text)
    assert "<" not in line
    assert ">" not in line
    items = _items(read_data(text), "reply")
    assert any(i["answers"][0]["answer"] == hostile for i in items)


RESULTS = "evaluation/core/results.csv"


def _results_verdicts() -> dict[tuple[str, str], tuple[bool | None, bool]]:
    flags = {"true": True, "false": False, "": None}
    core_ids = {r["id"] for r in read_csv(build_data.ROOT, build_data.QUESTIONS)}
    rows = [
        r
        for r in read_csv(build_data.ROOT, RESULTS)
        if r["id"] in core_ids and r["arm"] in explorer_items.BENCH_ARMS
    ]
    return {
        (r["id"], r["arm"]): (flags[r["lenient_match"]], r["citation_correct"] == "true")
        for r in rows
    }


def test_benchmark_verdicts_equal_scorer_results(page_data: dict[str, Any]) -> None:
    # catches no outcome check, a citation check gated on outcome, or a first-row-wins pick
    got = [
        ((i["id"], a["arm"]), (a["numeric_match"], a["citation_correct"]))
        for i in _items(page_data, "benchmark")
        for a in i["answers"]
    ]
    expected = _results_verdicts()
    assert dict(got) == expected
    assert len(got) == len(expected)


def test_reply_and_kg_answers_have_no_verdicts(page_data: dict[str, Any]) -> None:
    # catches verdicts computed for answers that have no gold number or gold ids
    answers = [a for o in ("reply", "kg_live") for i in _items(page_data, o) for a in i["answers"]]
    assert answers
    assert all(a["numeric_match"] is None and a["citation_correct"] is None for a in answers)


def test_numeric_match_needs_answered_outcome(
    root: Path, run_main: RunMain, page_data: dict[str, Any]
) -> None:
    # catches a numeric match that ignores the outcome of the run
    hit = next(
        (i["id"], a["arm"])
        for i in _items(page_data, "benchmark")
        for a in i["answers"]
        if a["numeric_match"] is True and a["citation_correct"] is True
    )
    rows = [r for r in read_csv(root, build_data.RUNS) if (r["id"], r["arm"]) == hit]
    with (root / build_data.RUNS).open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[-1]), lineterminator="\n")
        writer.writerow({**rows[-1], "outcome": "not_found"})
    assert run_main()[0] == 0
    items = {i["id"]: i for i in _items(read_data(_page(root)), "benchmark")}
    ans = next(a for a in items[hit[0]]["answers"] if a["arm"] == hit[1])
    assert (ans["numeric_match"], ans["citation_correct"]) == (False, True)


def _kg_gold_file(root: Path) -> dict[str, Any]:
    return json.loads((root / build_data.KG_GOLD).read_text(encoding="utf-8"))


def test_gold_values_come_from_the_snapshot(page_data: dict[str, Any]) -> None:
    # catches gold values on the wrong items, reordered, or a source/hash not from the file
    file = _kg_gold_file(build_data.ROOT)
    for item in page_data["items"]:
        want = file["gold"][item["id"]] if item["origin"] == "kg_live" else []
        assert item["gold_values"] == want
    assert page_data["recorded"]["kg_gold"] == {"source": file["source"], "sha256": file["sha256"]}


def test_snapshot_reproduces_stored_hit_flags() -> None:
    # catches a snapshot whose gold values do not give the recorded answer_hit of the live rows
    gold = _kg_gold_file(build_data.ROOT)["gold"]
    rows = [r for r in _jsonl(build_data.ROOT, build_data.OUTCOMES) if r["level"] == "live"]
    assert len(rows) == 40
    for row in rows:
        _, outcome = outcome_io.outcome_from_line(row)
        with_gold = dataclasses.replace(outcome, gold=tuple(gold[row["question_id"]]))
        assert harness.rescored(with_gold).answer_hit == row["answer_hit"], (
            row["question_id"],
            row["arm"],
        )


def test_live_question_without_gold_names_first_sorted_id(root: Path, run_main: RunMain) -> None:
    # catches a missing gold entry that is skipped, or the first missing id taken in file order
    rows = _jsonl(root, build_data.OUTCOMES)
    live = sorted({r["question_id"] for r in rows if r["level"] == "live"})
    file = _kg_gold_file(root)
    for qid in (live[7], live[3]):
        del file["gold"][qid]
    (root / build_data.KG_GOLD).write_text(json.dumps(file), encoding="utf-8")
    before = _page(root)
    code, out, err = run_main()
    assert (code, out) == (1, "")
    assert err == (
        f"build_data: {build_data.KG_GOLD} has no gold values for {live[3]}; "
        "rerun: uv run python -m frontend.explorer.kg_gold\n"
    )
    assert _page(root) == before
