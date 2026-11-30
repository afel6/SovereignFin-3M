"""Tests for verify.py: the one-command check of the headline numbers from the per-row files."""

from __future__ import annotations

import ast
import contextlib
import csv
import dataclasses
import gzip
import importlib.util
import io
import math
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

import numpy
import pytest

import verify
from evaluation.core import metrics as core_metrics
from evaluation.core import report
from evaluation.core.questions import read_questions
from evaluation.core.runner import read_runs
from evaluation.retrieval import metrics as retrieval_metrics
from rdl_engine import metrics as rdl_metrics

REPO = Path(__file__).resolve().parent.parent
RUNS = "evaluation/core/runs.csv"
OUTCOMES = "evaluation/kg/outcomes.jsonl"
QROWS = "evaluation/retrieval/rows_test.csv"
DROWS = "evaluation/rdl/rows_test.csv.gz"
QUESTIONS = "evaluation/core/questions.csv"
QUESTIONS_TWO = "evaluation/core/questions_two_source.csv"
QUESTIONS_HELDOUT = "evaluation/core/questions_heldout.csv"
NUMBER = r"[+-]?\d+(?:\.\d+)?(?:/\d+)?"

RA = "Retrieval, 10-K test split"
AD = "Anomaly detection, test AUPRC"
KG = "Knowledge graph on vs off"
NM = "Benchmark, 10-K numeric match (n=80)"
CC = "Benchmark, 10-K citation correct (n=120)"
DB = "Benchmark, database questions (system)"
LT = "Benchmark, latency"
L_NM, L_CC, L_LT = "numeric match (n=80)", "citation correct", "latency p50 / p95 (ms)"
L_ON = "ticker filter on (question names the company)"
L_OFF = "ticker filter off (the same questions)"
L_OR = "dataset's own ticker, every question (upper bound)"
L_KR = "retrieval, gold value in evidence (all 93)"
L_KL = "live LLM, gold value in the answer (20 questions)"
L_KW = "same, without pays_late_to"

BASE_EXPECTED = [
    ("core.code_version", "a009cad", RUNS, None, None),
    ("core.10k.system.numeric_match", "0.925", RUNS, NM, L_NM),
    ("core.10k.baseline.numeric_match", "0.875", RUNS, NM, L_NM),
    ("core.10k.system.citation_correct", "0.900", RUNS, CC, L_CC),
    ("core.10k.baseline.citation_correct", "0.825", RUNS, CC, L_CC),
    ("core.sql.system.citation_correct", "15/15", RUNS, DB, "SQL"),
    ("core.anomaly.system.citation_correct", "15/15", RUNS, DB, "anomaly"),
    ("core.10k.system.p50_ms", "4172", RUNS, LT, L_LT),
    ("core.10k.system.p95_ms", "7388", RUNS, LT, L_LT),
    ("core.10k.baseline.p50_ms", "2427", RUNS, LT, L_LT),
    ("core.10k.baseline.p95_ms", "6017", RUNS, LT, L_LT),
    ("core.system.questions", "150", RUNS, LT, None),
    ("core.system.p95_excl_429_s", "7.1", RUNS, LT, None),
    ("core.sql.system.p50_ms", "1443", RUNS, None, "SQL"),
    ("core.sql.system.p95_ms", "1798", RUNS, None, "SQL"),
    ("core.anomaly.system.p50_ms", "1364", RUNS, None, "anomaly"),
    ("core.anomaly.system.p95_ms", "3344", RUNS, None, "anomaly"),
    ("kg.retrieval.kg_on.evidence_hit", "77/93", OUTCOMES, KG, L_KR),
    ("kg.retrieval.kg_off.evidence_hit", "8/93", OUTCOMES, KG, L_KR),
    ("kg.live.kg_on.answer_hit", "17/20", OUTCOMES, KG, L_KL),
    ("kg.live.kg_off.answer_hit", "3/20", OUTCOMES, KG, L_KL),
    ("kg.live_without_pays_late_to.kg_on.answer_hit", "14/14", OUTCOMES, KG, L_KW),
    ("kg.live_without_pays_late_to.kg_off.answer_hit", "0/14", OUTCOMES, KG, L_KW),
    ("retrieval.test.same_rows.queries", "1782", QROWS, RA, L_ON),
    ("retrieval.test.filter_on.recall_at_5", "0.911", QROWS, RA, L_ON),
    ("retrieval.test.filter_off.recall_at_5", "0.868", QROWS, RA, L_OFF),
    ("retrieval.test.oracle.recall_at_5", "0.934", QROWS, RA, L_OR),
    ("retrieval.test.oracle.queries", "5564", QROWS, RA, L_OR),
    ("rdl.test.gbdt.auprc", "0.999", DROWS, AD, "B1 GBDT"),
    ("rdl.test.gnn.auprc", "0.974", DROWS, AD, "B2 GNN"),
    ("rdl.test.rules.auprc", "0.168", DROWS, AD, "B0 rules"),
]
INPUT_FILES = (RUNS, OUTCOMES, QROWS, DROWS, QUESTIONS, QUESTIONS_TWO, QUESTIONS_HELDOUT)
ARM4 = ("system", "baseline", "system_guard_off", "system_dense")
TWO_PARTS = ("tenk_part_right", "tenk_part_cited", "erp_part_right", "erp_part_cited")
# Every claim recomputed by verify_rules.py, with its source, in table order.
RULE_SOURCES = [
    ("core.10k.numeric_questions_strict", QUESTIONS),
    *[
        (f"core.10k.{arm}.{m}", RUNS)
        for arm in ARM4
        for m in ("numeric_match_strict", "hedged", "citation_precision")
    ],
    ("core.10k.system_guard_off.citation_correct", RUNS),
    ("core.10k.system_dense.citation_correct", RUNS),
    ("core.sql_list.system.total_correct", RUNS),
    ("two_source.questions", QUESTIONS_TWO),
    *[
        (f"two_source.{arm}.{m}", RUNS)
        for arm in ("system", "baseline")
        for m in (*TWO_PARTS, "both_right_and_cited")
    ],
    ("heldout.companies", QUESTIONS_HELDOUT),
    *[
        (f"heldout.{t}", RUNS)
        for t in (
            "sql.system.numeric_match",
            "sql.system.citation_correct",
            "sql_list.system.precision",
            "sql_list.system.recall",
            "sql_list.system.total_correct",
            "anomaly.system.citation_correct",
        )
    ],
    *[
        (f"kg_recomputed.{g}.{a}.{k}", OUTCOMES)
        for g, k in (
            ("retrieval", "evidence_hit"),
            ("live", "answer_hit"),
            ("live_without_pays_late_to", "answer_hit"),
        )
        for a in ("kg_on", "kg_off")
    ],
    ("kg_recomputed.stored_flag_mismatches", OUTCOMES),
]
RULE_VALUES = {
    "core.10k.numeric_questions_strict": "75",
    "core.10k.system.numeric_match_strict": "0.920",
    "core.10k.system.hedged": "0/75",
    "core.10k.system.citation_precision": "0.720",
    "core.10k.baseline.numeric_match_strict": "0.867",
    "core.10k.baseline.hedged": "0/75",
    "core.10k.baseline.citation_precision": "0.773",
    "core.10k.system_guard_off.numeric_match_strict": "0.947",
    "core.10k.system_guard_off.hedged": "0/75",
    "core.10k.system_guard_off.citation_precision": "0.721",
    "core.10k.system_dense.numeric_match_strict": "0.920",
    "core.10k.system_dense.hedged": "0/75",
    "core.10k.system_dense.citation_precision": "0.707",
    "core.10k.system_guard_off.citation_correct": "0.925",
    "core.10k.system_dense.citation_correct": "0.867",
    "core.sql_list.system.total_correct": "3/3",
    "two_source.questions": "20",
    "two_source.system.tenk_part_right": "18/20",
    "two_source.system.tenk_part_cited": "18/20",
    "two_source.system.erp_part_right": "19/20",
    "two_source.system.erp_part_cited": "19/20",
    "two_source.system.both_right_and_cited": "16/20",
    "two_source.baseline.tenk_part_right": "16/20",
    "two_source.baseline.tenk_part_cited": "16/20",
    "two_source.baseline.erp_part_right": "0/20",
    "two_source.baseline.erp_part_cited": "0/20",
    "two_source.baseline.both_right_and_cited": "0/20",
    "heldout.companies": "15",
    "heldout.sql.system.numeric_match": "53/60",
    "heldout.sql.system.citation_correct": "61/75",
    "heldout.sql_list.system.precision": "1.000",
    "heldout.sql_list.system.recall": "0.490",
    "heldout.sql_list.system.total_correct": "5/15",
    "heldout.anomaly.system.citation_correct": "15/15",
    "kg_recomputed.retrieval.kg_on.evidence_hit": "77/93",
    "kg_recomputed.retrieval.kg_off.evidence_hit": "8/93",
    "kg_recomputed.live.kg_on.answer_hit": "17/20",
    "kg_recomputed.live.kg_off.answer_hit": "3/20",
    "kg_recomputed.live_without_pays_late_to.kg_on.answer_hit": "14/14",
    "kg_recomputed.live_without_pays_late_to.kg_off.answer_hit": "0/14",
    "kg_recomputed.stored_flag_mismatches": "0",
}
RULE_EXPECTED = [(n, RULE_VALUES[n], s, None, None) for n, s in RULE_SOURCES]
EXPECTED_CLAIMS = BASE_EXPECTED + RULE_EXPECTED
TOTAL = len(EXPECTED_CLAIMS)
RULE_NAMES = [n for n, _ in RULE_SOURCES]
LATENCY_NAMES = [
    c[0] for c in EXPECTED_CLAIMS if c[0].endswith(("p50_ms", "p95_ms", "p95_excl_429_s"))
]
SOURCE_NAMES = {rel: [c[0] for c in EXPECTED_CLAIMS if c[2] == rel] for rel in INPUT_FILES}
BASE_NAMES = {rel: [c[0] for c in BASE_EXPECTED if c[2] == rel] for rel in INPUT_FILES}
CORE_NAMES = [n for n in BASE_NAMES[RUNS] if n != "core.code_version"]


# ---------------------------------------------------------------- helpers


def read_csv(path: Path, opener=open) -> list[dict[str, str]]:
    with opener(path, "rt", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def copy_inputs(dest: Path) -> Path:
    for rel in INPUT_FILES:
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / rel, target)
    return dest


def run_main(root: Path, capsys) -> tuple[int, dict[str, str], str]:
    """Run verify.main; return exit code, claim name -> output line, and the raw output."""
    code = verify.main([], root=root)
    captured = capsys.readouterr()
    assert "Traceback" not in captured.out + captured.err
    lines = {}
    for line in captured.out.splitlines():
        parts = line.split(" ")
        if parts[0] in ("PASS", "FAIL") and len(parts) > 1:
            lines[parts[1]] = line
    return code, lines, captured.out


def claim_got(out: str) -> dict[str, str]:
    """PASS and FAIL output lines -> claim name -> printed got value."""
    found = {}
    for line in out.splitlines():
        match = re.fullmatch(r"(?:PASS|FAIL) (\S+) expected=\S+ got=(\S+) source=\S+", line)
        if match:
            found[match.group(1)] = match.group(2)
    return found


def verify_output(root: Path) -> str:
    """Run verify.main on root and return what it printed (exit code not asserted)."""
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        verify.main([], root=root)
    assert "Traceback" not in buffer.getvalue()
    return buffer.getvalue()


def table_rows(text: str) -> list[list[str]]:
    """Cells of every markdown table row (not the separator line)."""
    rows = []
    for line in text.splitlines():
        if line.startswith("|") and not re.fullmatch(r"[|\s:-]+", line):
            rows.append([c.strip() for c in line.strip().strip("|").split("|")])
    return rows


def tokens(cells: list[str]) -> Counter:
    return Counter(t for cell in cells for t in re.findall(NUMBER, cell))


def expected_of(field: str, value: str) -> Counter:
    """Expected values of verify.CLAIMS whose `field` ("readme" or "slide") is `value`."""
    return Counter(c.expected for c in verify.CLAIMS if getattr(c, field) == value)


def core_expected(name: str, scored: list, summaries: dict) -> str:
    """The project's own number for a core claim, formatted as verify prints it."""
    parts = name.split(".")
    if name == "core.system.questions":
        return str(sum(1 for s in scored if s.arm == "system"))
    if name == "core.system.p95_excl_429_s":
        return f"{report.p95_system_s(scored):.1f}"
    kind = {"10k": "tenk"}.get(parts[1], parts[1])
    group = summaries[(kind, parts[2])]
    metric = parts[3]
    if metric == "numeric_match":
        # lenient_match is the project number the 31 legacy verify claims are checked
        # against (any number within 1% of the stored gold, hedges allowed).
        return f"{group.lenient_match_rate:.3f}"
    if metric == "citation_correct" and kind == "tenk":
        return f"{group.citation_correct_rate:.3f}"
    if metric == "citation_correct":
        hits = sum(1 for s in scored if (s.kind, s.arm) == (kind, parts[2]) and s.citation_correct)
        return f"{hits}/{group.n}"
    return f"{getattr(group, metric):.0f}"


def split_ranks(row: dict[str, str]) -> list[int]:
    return [int(x) for x in row["ranks"].split(";") if x]


# ---------------------------------------------------------------- fixtures


@pytest.fixture(scope="module")
def measured() -> dict[str, str]:
    return verify.measure(verify.ROOT)


@pytest.fixture(scope="module")
def core():
    questions = read_questions(REPO / QUESTIONS)
    runs = read_runs(REPO / RUNS)
    scored = report.score_all(questions, runs)
    summaries = {(g.kind, g.arm): g for g in report.summarize(scored)}
    return questions, runs, scored, summaries


@pytest.fixture(scope="module")
def retrieval_rows() -> list[dict[str, str]]:
    return read_csv(REPO / QROWS)


@pytest.fixture(scope="module")
def rdl_rows() -> list[dict[str, str]]:
    return read_csv(REPO / DROWS, opener=gzip.open)


# ---------------------------------------------------------------- tests


def test_verify_imports_only_the_standard_library() -> None:
    """verify.py uses the standard library only. Fails if verify imports numpy or evaluation.*."""
    names = set()
    for name in ("verify.py", "verify_rules.py"):
        tree = ast.parse((REPO / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                assert node.level == 0, "relative import"
                names.add((node.module or "").split(".")[0])
    assert names
    assert all(n in sys.stdlib_module_names or n in {"__future__", "verify"} for n in names), names


def test_claims_table_equals_expected_rows_in_order() -> None:
    """CLAIMS: the 31 base rows, then the 41 rule rows, unique names; INPUTS = the 4 sources
    + the 3 question files."""
    assert [dataclasses.astuple(c) for c in verify.CLAIMS] == EXPECTED_CLAIMS
    assert [dataclasses.astuple(c) for c in verify.BASE_CLAIMS] == BASE_EXPECTED
    assert len({c.name for c in verify.CLAIMS}) == TOTAL == 72
    assert set(verify.INPUTS) == set(INPUT_FILES)
    assert len(verify.INPUTS) == len(INPUT_FILES)


NUMERIC_STRINGS = [
    ("$1.2 billion", 1.2e9),
    ("1,234 million", 1.234e9),
    ("It was 45.6% [E1]", 45.6),
    ("about 69% of sales [1]", 69.0),
    ("In 2023 sales were 2023", 2023.0),
    ("12 thousand", 12.0),
    ("no number here", 5.0),
]


@pytest.mark.parametrize(("answer", "gold"), NUMERIC_STRINGS)
def test_numeric_match_equals_project_on_sample_strings(answer: str, gold: float) -> None:
    """numeric_match = evaluation.core.metrics.numeric_match (scale=True)."""
    assert verify.numeric_match(answer, gold) == core_metrics.numeric_match(answer, gold)


def test_numeric_match_equals_project_on_every_committed_pair(core) -> None:
    """numeric_match: same verdict on every latest (id, arm) row with a gold number."""
    questions, runs = core[0], core[1]
    latest = report.latest(runs, frozenset(q.id for q in questions))
    gold = {q.id: q.gold_number for q in questions if q.gold_number is not None}
    pairs = 0
    for (qid, _arm), row in latest.items():
        if qid in gold:
            pairs += 1
            want = core_metrics.numeric_match(row["answer"], gold[qid])
            assert verify.numeric_match(row["answer"], gold[qid]) == want
    assert pairs > 100


@pytest.mark.parametrize("q", [50, 95])
def test_percentile_equals_numpy_on_core_latency_lists(core, q: int) -> None:
    """percentile = numpy.percentile (linear) on every (kind, arm) latency list."""
    scored = core[2]
    groups = {(s.kind, s.arm) for s in scored}
    assert groups
    for kind, arm in groups:
        values = [s.latency_ms for s in scored if (s.kind, s.arm) == (kind, arm)]
        got = verify.percentile(values, q)
        assert math.isclose(got, numpy.percentile(values, q), rel_tol=1e-12)


@pytest.mark.parametrize("values", [[7.0], [3.0, 10.0], [1.0, 5.0, 2.0, 9.0]])
@pytest.mark.parametrize("q", [50, 95])
def test_percentile_equals_numpy_on_small_lists(values: list[float], q: int) -> None:
    """percentile: linear interpolation on 1, 2 and 4 values."""
    assert math.isclose(verify.percentile(values, q), numpy.percentile(values, q), rel_tol=1e-12)


def test_average_precision_equals_rdl_engine_on_every_score_column(rdl_rows) -> None:
    """average_precision = rdl_engine.metrics.average_precision on each score column."""
    labels = [int(r["label"]) for r in rdl_rows]
    columns = [c for c in rdl_rows[0] if c not in ("transaction_id", "label")]
    assert columns[0] == "b0_rules" and len(columns) >= 3
    for column in columns:
        scores = [float(r[column]) for r in rdl_rows]
        want = rdl_metrics.average_precision(labels, scores)
        assert math.isclose(verify.average_precision(labels, scores), want, rel_tol=1e-12)


def test_average_precision_equals_rdl_engine_on_tied_scores() -> None:
    """average_precision: tie handling matches the project's (fails on a naive sort)."""
    labels, scores = [1, 0, 1, 0, 0], [0.5, 0.5, 0.5, 0.1, 0.5]
    want = rdl_metrics.average_precision(labels, scores)
    assert math.isclose(verify.average_precision(labels, scores), want, rel_tol=1e-12)


def test_recall_at_k_equals_retrieval_metric_on_every_row(retrieval_rows) -> None:
    """recall_at_k: rebuild a ranked list from each row; same value as the project's."""
    assert retrieval_rows
    for row in retrieval_rows:
        ranks, relevant = split_ranks(row), int(row["relevant"])
        ranked = [f"r{i}" if i in ranks else f"x{i}" for i in range(1, 11)]
        ids = {f"r{i}" for i in ranks} | {f"z{j}" for j in range(relevant - len(ranks))}
        for k in (1, 5, 10):
            want = retrieval_metrics.recall_at_k(ranked, ids, k)
            assert math.isclose(verify.recall_at_k(ranks, relevant, k), want, rel_tol=1e-12)


def test_retrieval_rows_means_equal_results_test_table(retrieval_rows) -> None:
    """Per mode the mean Recall@1/5/10 and the row count equal the results_test.md cells."""
    text = (REPO / "evaluation/retrieval/results_test.md").read_text(encoding="utf-8")
    table = [r for r in table_rows(text) if re.fullmatch(r"\d+", r[1])]
    assert len(table) == 3
    for mode, cells in zip(("oracle", "on", "off"), table, strict=True):
        rows = [r for r in retrieval_rows if r["mode"] == mode]
        assert len(rows) == int(cells[1])
        for k, cell in zip((1, 5, 10), cells[2:5], strict=True):
            total = sum(verify.recall_at_k(split_ranks(r), int(r["relevant"]), k) for r in rows)
            assert f"{total / len(rows):.3f}" == cell


@pytest.mark.parametrize("name", CORE_NAMES)
def test_core_claim_equals_project_report_number(measured, core, name: str) -> None:
    """Core claims: verify's value equals evaluation.core.report's own summary."""
    assert measured[name] == core_expected(name, core[2], core[3])


def test_core_code_version_is_the_single_committed_version(measured) -> None:
    """code_version: every runs.csv row carries a009cad."""
    assert measured["core.code_version"] == "a009cad"


def test_rdl_claims_equal_main_results_table(measured) -> None:
    """RDL claims equal the test AUPRC means of the Main results table."""
    text = (REPO / "evaluation/rdl/results.md").read_text(encoding="utf-8")
    main = text.split("## Main results", 1)[1].split("\n## ", 1)[0]
    table = {r[0]: r[2].split("±")[0].strip() for r in table_rows(main)}
    assert measured["rdl.test.gbdt.auprc"] == table["B1 GBDT"]
    assert measured["rdl.test.gnn.auprc"] == table["B2 GNN"]
    assert measured["rdl.test.rules.auprc"] == table["B0 rules"]


def count_of(cell: str) -> str:
    return cell.split(" ")[0]


def test_kg_claims_equal_results_md_counts(measured) -> None:
    """KG claims equal the counts in kg/results.md (retrieval and live tables)."""
    text = (REPO / "evaluation/kg/results.md").read_text(encoding="utf-8")
    retrieval, live = text.split("## End to end", 1)
    first = {r[0]: r for r in table_rows(retrieval)}
    second = {r[0]: r for r in table_rows(live)}
    assert measured["kg.retrieval.kg_on.evidence_hit"] == count_of(first["all"][2])
    assert measured["kg.retrieval.kg_off.evidence_hit"] == count_of(first["all"][3])
    assert measured["kg.live.kg_on.answer_hit"] == count_of(second["all"][4])
    assert measured["kg.live.kg_off.answer_hit"] == count_of(second["all"][5])
    without = second["all except pays_late_to"]
    assert measured["kg.live_without_pays_late_to.kg_on.answer_hit"] == count_of(without[4])
    assert measured["kg.live_without_pays_late_to.kg_off.answer_hit"] == count_of(without[5])


def test_main_prints_one_pass_line_per_claim_then_summary(capsys) -> None:
    """Output: one PASS line per claim in table order, then the summary line last, exit 0,
    ASCII.

    Fails if a claim line is missing, reordered or not counted, or a line is printed after the
    summary.
    """
    code = verify.main([], root=verify.ROOT)
    out = capsys.readouterr().out
    assert code == 0
    assert out.isascii()
    lines = out.splitlines()
    want = [f"PASS {c[0]} expected={c[1]} got={c[1]} source={c[2]}" for c in EXPECTED_CLAIMS]
    assert lines[:TOTAL] == want
    assert sum(1 for line in lines if line.startswith("PASS ")) == TOTAL
    assert lines[-1] == f"verify: all {TOTAL} claims pass"
    assert len(lines) == TOTAL + 1


def readme_results() -> list[list[str]]:
    text = (REPO / "README.md").read_text(encoding="utf-8")
    section = text.split("\n## Results", 1)[1]
    lines = []
    for line in section.splitlines()[1:]:
        if line.startswith("|"):
            lines.append(line)
        elif lines:
            break
    return table_rows("\n".join(lines))


def test_readme_results_table_has_the_area_result_source_header() -> None:
    """README contract: the first table after ## Results has the Area, Result, Source header."""
    assert readme_results()[0] == ["Area", "Result", "Source"]


def test_readme_rows_state_every_claim_value_of_their_area() -> None:
    """README contract: an Area's claim values are a sub-multiset of its Result tokens."""
    rows = {r[0]: r for r in readme_results()[1:]}
    for area in {c.readme for c in verify.CLAIMS if c.readme}:
        assert area in rows, area
        missing = expected_of("readme", area) - tokens([rows[area][1]])
        assert not missing, (area, missing)


def test_every_readme_results_row_has_a_claim() -> None:
    """README contract: no README Results row without a claim."""
    areas = {c.readme for c in verify.CLAIMS}
    assert [r[0] for r in readme_results()[1:] if r[0] not in areas] == []


def slide_rows() -> list[list[str]]:
    text = (REPO / "docs/presentation/core/slides.md").read_text(encoding="utf-8")
    return [[c.replace("**", "").strip() for c in r] for r in table_rows(text)]


def test_every_slide_label_matches_exactly_one_table_row() -> None:
    """Slides contract: a claim's slide label names one row of slides.md."""
    firsts = Counter(r[0] for r in slide_rows())
    for label in {c.slide for c in verify.CLAIMS if c.slide}:
        assert firsts[label] == 1, (label, firsts[label])


def test_slide_rows_state_every_claim_value_of_their_label() -> None:
    """Slides contract: a label's claim values are a sub-multiset of its row's other cells."""
    rows = {r[0]: r for r in slide_rows()}
    for label in {c.slide for c in verify.CLAIMS if c.slide}:
        missing = expected_of("slide", label) - tokens(rows[label][1:])
        assert not missing, (label, missing)


def test_list_prints_claims_and_the_scope_note_without_reading_files(tmp_path, capsys) -> None:
    """--list: one line per claim in table order, then SCOPE_NOTE; exit 0, no file read.

    Fails if a claim line is missing or reordered, or the note is missing or reworded.
    """
    code = verify.main(["--list"], root=tmp_path)
    lines = capsys.readouterr().out.splitlines()
    assert code == 0
    assert lines[:TOTAL] == [f"{c[0]}  expected={c[1]}  source={c[2]}" for c in EXPECTED_CLAIMS]
    assert len(lines) == TOTAL + 1
    assert "confidence intervals" in lines[-1]


def test_corrupted_off_ranks_fail_only_the_filter_off_claim(tmp_path, capsys) -> None:
    """A wrong number FAILs with the measured value, others PASS, exit 1."""
    root = copy_inputs(tmp_path)
    rows = read_csv(root / QROWS)
    write_csv(root / QROWS, [{**r, "ranks": ""} if r["mode"] == "off" else r for r in rows])
    code, lines, out = run_main(root, capsys)
    target = "retrieval.test.filter_off.recall_at_5"
    assert code == 1
    assert lines[target].startswith("FAIL ")
    assert " got=0.000 " in lines[target]
    assert [n for n, line in lines.items() if line.startswith("FAIL")] == [target]
    assert out.splitlines()[-1] == f"verify: 1 of {TOTAL} claims fail"


def test_mixed_code_versions_fail_code_version_claim(tmp_path, capsys) -> None:
    """code_version: any row with another version fails; got lists sorted distinct values."""
    root = copy_inputs(tmp_path)
    rows = read_csv(root / RUNS)
    version = rows[-1]["code_version"]
    rows[-1]["code_version"] = f"{version}-dirty"
    write_csv(root / RUNS, rows)
    code, lines, out = run_main(root, capsys)
    assert code == 1
    assert lines["core.code_version"].startswith("FAIL ")
    assert f" got={version},{version}-dirty " in lines["core.code_version"]
    assert out.splitlines()[-1] == f"verify: 1 of {TOTAL} claims fail"


def assert_only_these_fail(lines: dict[str, str], names: list[str], word: str) -> None:
    for name in names:
        assert lines[name].startswith("FAIL "), lines[name]
        assert f" got={word} " in lines[name], lines[name]
    for name, line in lines.items():
        if name not in names:
            assert line.startswith("PASS"), line


def test_missing_outcomes_file_gives_missing_for_kg_claims_only(tmp_path, capsys) -> None:
    """A missing source gives got=missing for each of its claims, no traceback."""
    root = copy_inputs(tmp_path)
    (root / OUTCOMES).unlink()
    code, lines, _ = run_main(root, capsys)
    assert len(SOURCE_NAMES[OUTCOMES]) == 13
    assert code == 1
    assert_only_these_fail(lines, SOURCE_NAMES[OUTCOMES], "missing")


def break_gz(path: Path) -> None:
    data = path.read_bytes()
    path.write_bytes(data[: len(data) // 2])


def break_json(path: Path) -> None:
    with path.open("ab") as handle:
        handle.write(b"{not json\n")


def break_utf8(path: Path) -> None:
    path.write_bytes(b"\xff\xfe")


def break_nesting(path: Path) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write("[" * 100_000 + "\n")


def keep_only_header(path: Path) -> None:
    header = gzip.decompress(path.read_bytes()).split(b"\n", 1)[0]
    path.write_bytes(gzip.compress(header + b"\n"))


@pytest.mark.parametrize(
    ("rel", "damage"),
    [
        (DROWS, break_gz),
        (DROWS, keep_only_header),
        (OUTCOMES, break_json),
        (OUTCOMES, break_nesting),
        (QROWS, break_utf8),
    ],
    ids=["truncated-gz", "header-only-gz", "bad-json", "deep-json", "bad-utf8"],
)
def test_unreadable_source_gives_unreadable_for_its_claims(tmp_path, capsys, rel, damage) -> None:
    """A damaged source file gives got=unreadable on each of its claims, no traceback."""
    root = copy_inputs(tmp_path)
    damage(root / rel)
    code, lines, _ = run_main(root, capsys)
    assert code == 1
    assert_only_these_fail(lines, SOURCE_NAMES[rel], "unreadable")


@pytest.mark.parametrize(
    ("field", "value"),
    [("latency_ms", "slow"), ("latency_ms", "inf"), ("backoff_429_ms", "nan")],
    ids=["word-latency", "infinite-latency", "nan-backoff"],
)
def test_bad_latency_gives_unreadable_for_every_runs_claim(tmp_path, capsys, field, value) -> None:
    """A latency_ms or backoff_429_ms that is no finite number, in any one row, damages
    runs.csv: every claim read from it, base and rule claims alike, gives got=unreadable; the
    other claims pass.

    Fails if a claim that reads no latency, or reads only other rows, still yields a number.
    """
    root = copy_inputs(tmp_path)
    rows = read_csv(root / RUNS)
    write_csv(root / RUNS, [*rows[:-1], {**rows[-1], field: value}])
    code, lines, _ = run_main(root, capsys)
    assert code == 1
    assert set(LATENCY_NAMES) < set(SOURCE_NAMES[RUNS])
    assert_only_these_fail(lines, SOURCE_NAMES[RUNS], "unreadable")


def test_short_runs_row_gives_unreadable_for_core_claims(tmp_path, capsys) -> None:
    """A runs.csv row with missing trailing fields is unreadable, no traceback."""
    root = copy_inputs(tmp_path)
    first = read_csv(root / RUNS)[0]
    with (root / RUNS).open("a", encoding="utf-8", newline="") as handle:
        handle.write(f"{first['id']},{first['kind']},{first['arm']}\n")
    code, lines, _ = run_main(root, capsys)
    assert code == 1
    assert_only_these_fail(lines, SOURCE_NAMES[RUNS], "unreadable")


def test_non_ascii_value_in_a_file_is_printed_as_ascii(tmp_path, capsys) -> None:
    """ASCII output even when a file holds other characters."""
    root = copy_inputs(tmp_path)
    rows = read_csv(root / RUNS)
    write_csv(root / RUNS, [{**r, "code_version": "688a60a–x"} for r in rows])
    code, lines, text = run_main(root, capsys)
    assert code == 1
    assert text.isascii()
    assert lines["core.code_version"].startswith("FAIL "), lines["core.code_version"]


def test_stranger_run_in_a_folder_with_only_verify_and_inputs(tmp_path) -> None:
    """python -I -S verify.py works with the standard library alone and passes."""
    root = copy_inputs(tmp_path)
    shutil.copyfile(REPO / "verify.py", root / "verify.py")
    shutil.copyfile(REPO / "verify_rules.py", root / "verify_rules.py")
    done = subprocess.run(
        [sys.executable, "-I", "-S", "verify.py"],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=300,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-500:]
    assert done.stdout.splitlines()[-1] == f"verify: all {TOTAL} claims pass"


def test_missing_rules_file_gives_one_friendly_line_and_exit_2(tmp_path) -> None:
    """Without verify_rules.py beside it, verify.py says so in one stderr line, no traceback."""
    shutil.copyfile(REPO / "verify.py", tmp_path / "verify.py")
    done = subprocess.run(
        [sys.executable, "-I", "-S", "verify.py"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=300,
        check=False,
    )
    assert done.returncode == 2
    assert done.stderr.splitlines() == ["verify: verify_rules.py is missing beside verify.py."]
    assert done.stdout == ""


def run_lone_verify(folder, *args):
    return subprocess.run(
        [sys.executable, "-I", "-S", "verify.py", *args],
        cwd=folder,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=300,
        check=False,
    )


def test_rules_file_that_is_a_directory_gives_the_cannot_be_read_line(tmp_path) -> None:
    shutil.copyfile(REPO / "verify.py", tmp_path / "verify.py")
    (tmp_path / "verify_rules.py").mkdir()
    done = run_lone_verify(tmp_path)
    assert done.returncode == 2
    assert done.stderr.splitlines() == ["verify: verify_rules.py beside verify.py cannot be read."]
    assert done.stdout == ""


def test_rules_file_with_a_syntax_error_gives_the_cannot_be_loaded_line(tmp_path) -> None:
    shutil.copyfile(REPO / "verify.py", tmp_path / "verify.py")
    (tmp_path / "verify_rules.py").write_text("def (:", encoding="utf-8")
    done = run_lone_verify(tmp_path)
    assert done.returncode == 2
    assert done.stderr.splitlines() == [
        "verify: verify_rules.py beside verify.py cannot be loaded."
    ]
    assert done.stdout == ""


def test_list_needs_no_rules_file_and_prints_the_same_lines(tmp_path) -> None:
    shutil.copyfile(REPO / "verify.py", tmp_path / "verify.py")
    alone = run_lone_verify(tmp_path, "--list")
    full = run_lone_verify(REPO, "--list")
    assert alone.returncode == 0, alone.stderr[-500:]
    assert alone.stdout == full.stdout
    assert alone.stderr == ""


def test_verify_imports_alone_from_a_folder_with_only_verify(tmp_path) -> None:
    """Loading verify.py by path needs no verify_rules.py (the explorer does this)."""
    shutil.copyfile(REPO / "verify.py", tmp_path / "verify.py")
    spec = importlib.util.spec_from_file_location("lone_verify", tmp_path / "verify.py")
    lone = importlib.util.module_from_spec(spec)
    sys.modules["lone_verify"] = lone
    try:
        spec.loader.exec_module(lone)
    finally:
        del sys.modules["lone_verify"]
    assert len(lone.CLAIMS) == TOTAL
    assert lone.numeric_match("It was $1.2 billion", 1.2e9)
    assert lone.RULE_CLAIMS
