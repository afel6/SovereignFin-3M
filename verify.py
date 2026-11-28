"""Check the headline results of this repository from its committed per-row files.

Run `python verify.py` from a fresh clone: it needs no install, no network and no keys, only
Python 3.11 or newer and the standard library. It reads the per-row files listed in INPUTS
(benchmark runs, knowledge-graph outcomes, retrieval rows and anomaly-model scores), recomputes
the headline point estimates and counts listed in CLAIMS (the README results table and the slides
state them) and prints one PASS or FAIL line per claim. Differences, confidence intervals,
standard deviations, p-values and targets stay with the report code.
The exit code is 0 only when every claim passes. `python verify.py --list` prints the claims
without reading any file, verify_rules.py included. Pending claims (PENDING_CLAIMS, for rows a
later live run adds) are recomputed and printed after the claims, as PENDING lines; they are
not counted and never change the exit code.
The pending-claim rules live in verify_rules.py beside it and load only when pending values are
computed (`python verify.py` loads them before it prints anything; `--list` never does);
importing this file needs nothing else.
"""

from __future__ import annotations

import argparse
import csv
import functools
import gzip
import importlib.util
import json
import math
import re
import sys
import zlib
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RULES_NAME = "verify_rules"
RULES_MISSING = "verify: verify_rules.py is missing beside verify.py."
RULES_UNREADABLE = "verify: verify_rules.py beside verify.py cannot be read."
RULES_BROKEN = "verify: verify_rules.py beside verify.py cannot be loaded."


@functools.cache
def _rules():
    """Load verify_rules.py from the folder of this file, whatever sys.path holds."""
    path = Path(__file__).resolve().with_name(f"{RULES_NAME}.py")
    spec = importlib.util.spec_from_file_location(RULES_NAME, path)
    if spec is None or spec.loader is None:
        raise ImportError(str(path))
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("verify", sys.modules[__name__])  # the rules import their shared names
    sys.modules[RULES_NAME] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(RULES_NAME, None)
        raise
    return module


def pending_values(root: Path) -> dict[str, str]:
    """Recompute the pending claims from the files under root (rules loaded on first use)."""
    return _rules().pending_values(root)


MISSING = "missing"
UNREADABLE = "unreadable"
NUMERIC_TOLERANCE = 0.01
ID_SEPARATOR = ";"
UNROUTED_RELATION = "pays_late_to"
SCALES = {"thousand": 1e3, "million": 1e6, "billion": 1e9}
MARKER_RE = re.compile(r"\[E?\d+(?:\s*,\s*E?\d+)*\]")
NUMBER_RE = re.compile(
    r"(?P<dollar>\$)?(?P<num>\d[\d,]*(?:\.\d+)?)"
    r"(?:(?P<pct>%)|\s*\b(?P<scale>thousand|million|billion)\b)?",
    re.IGNORECASE,
)

TODO = "TODO"

RUNS = "evaluation/core/runs.csv"
OUTCOMES = "evaluation/kg/outcomes.jsonl"
OUTCOMES_NEXT = "evaluation/kg/outcomes_next.jsonl"
QROWS = "evaluation/retrieval/rows_test.csv"
DROWS = "evaluation/rdl/rows_test.csv.gz"
QUESTIONS = "evaluation/core/questions.csv"
QUESTIONS_TWO = "evaluation/core/questions_two_source.csv"
QUESTIONS_HELDOUT = "evaluation/core/questions_heldout.csv"

ARMS = ("system", "baseline", "system_guard_off", "system_dense")
TWO_SOURCE_PARTS = ("tenk_part_right", "tenk_part_cited", "erp_part_right", "erp_part_cited")


MISMATCHES = "kg_recomputed.stored_flag_mismatches"
KG_PENDING = tuple(
    (group, arm, key)
    for group, key in (
        ("retrieval", "evidence_hit"),
        ("live", "answer_hit"),
        ("live_without_pays_late_to", "answer_hit"),
    )
    for arm in ("kg_on", "kg_off")
)

MS_PER_S = 1000.0
RECALL_K = 5
P50, P95 = 50, 95
RANK_SEPARATOR = ";"
MODE_ORACLE, MODE_ON, MODE_OFF = "oracle", "on", "off"
SCOPE_NOTE = (
    "Point estimates and counts only: confidence intervals, standard deviations and p-values "
    "are not recomputed here and stay with the report code "
    "(evaluation/core/report.py, evaluation/rdl/run.py)."
)


@dataclass(frozen=True)
class Claim:
    """One headline number: its expected text, its per-row source and where the docs state it."""

    name: str
    expected: str
    source: str
    readme: str | None
    slide: str | None


PENDING_NOTE = (
    "Pending claims are recomputed and printed but not counted; their expected values are "
    "filled in after the next live run, when they join the claims above."
)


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

# fmt: off
CLAIMS: tuple[Claim, ...] = (
    Claim("core.code_version", "688a60a", RUNS, None, None),
    Claim("core.10k.system.numeric_match", "0.925", RUNS, NM, L_NM),
    Claim("core.10k.baseline.numeric_match", "0.887", RUNS, NM, L_NM),
    Claim("core.10k.system.citation_correct", "0.900", RUNS, CC, L_CC),
    Claim("core.10k.baseline.citation_correct", "0.825", RUNS, CC, L_CC),
    Claim("core.sql.system.citation_correct", "15/15", RUNS, DB, "SQL"),
    Claim("core.anomaly.system.citation_correct", "15/15", RUNS, DB, "anomaly"),
    Claim("core.10k.system.p50_ms", "3586", RUNS, LT, L_LT),
    Claim("core.10k.system.p95_ms", "6377", RUNS, LT, L_LT),
    Claim("core.10k.baseline.p50_ms", "1823", RUNS, LT, L_LT),
    Claim("core.10k.baseline.p95_ms", "3879", RUNS, LT, L_LT),
    Claim("core.system.questions", "150", RUNS, LT, None),
    Claim("core.system.p95_excl_429_s", "6.3", RUNS, LT, None),
    Claim("core.sql.system.p50_ms", "1508", RUNS, None, "SQL"),
    Claim("core.sql.system.p95_ms", "1831", RUNS, None, "SQL"),
    Claim("core.anomaly.system.p50_ms", "1331", RUNS, None, "anomaly"),
    Claim("core.anomaly.system.p95_ms", "1555", RUNS, None, "anomaly"),
    Claim("kg.retrieval.kg_on.evidence_hit", "57/93", OUTCOMES, KG, L_KR),
    Claim("kg.retrieval.kg_off.evidence_hit", "9/93", OUTCOMES, KG, L_KR),
    Claim("kg.live.kg_on.answer_hit", "15/20", OUTCOMES, KG, L_KL),
    Claim("kg.live.kg_off.answer_hit", "4/20", OUTCOMES, KG, L_KL),
    Claim("kg.live_without_pays_late_to.kg_on.answer_hit", "11/14", OUTCOMES, KG, L_KW),
    Claim("kg.live_without_pays_late_to.kg_off.answer_hit", "0/14", OUTCOMES, KG, L_KW),
    Claim("retrieval.test.same_rows.queries", "1782", QROWS, RA, L_ON),
    Claim("retrieval.test.filter_on.recall_at_5", "0.911", QROWS, RA, L_ON),
    Claim("retrieval.test.filter_off.recall_at_5", "0.868", QROWS, RA, L_OFF),
    Claim("retrieval.test.oracle.recall_at_5", "0.934", QROWS, RA, L_OR),
    Claim("retrieval.test.oracle.queries", "5564", QROWS, RA, L_OR),
    Claim("rdl.test.gbdt.auprc", "0.999", DROWS, AD, "B1 GBDT"),
    Claim("rdl.test.gnn.auprc", "0.974", DROWS, AD, "B2 GNN"),
    Claim("rdl.test.rules.auprc", "0.168", DROWS, AD, "B0 rules"),
)
# fmt: on

INPUTS: tuple[str, ...] = (
    RUNS,
    OUTCOMES,
    OUTCOMES_NEXT,
    QROWS,
    DROWS,
    QUESTIONS,
    QUESTIONS_TWO,
    QUESTIONS_HELDOUT,
)


def pending_names() -> list[tuple[str, str]]:
    out = [("core.10k.numeric_questions_strict", QUESTIONS)]
    for arm in ARMS:
        out += [(f"core.10k.{arm}.{m}", RUNS) for m in ("numeric_match_strict", "hedged")]
        out.append((f"core.10k.{arm}.citation_precision", RUNS))
    out += [(f"core.10k.{a}.citation_correct", RUNS) for a in ("system_guard_off", "system_dense")]
    out.append(("core.sql_list.system.total_correct", RUNS))
    out.append(("two_source.questions", QUESTIONS_TWO))
    for arm in ("system", "baseline"):
        parts = (*TWO_SOURCE_PARTS, "both_right_and_cited")
        out += [(f"two_source.{arm}.{m}", RUNS) for m in parts]
    out.append(("heldout.companies", QUESTIONS_HELDOUT))
    for tail in (
        "sql.system.numeric_match",
        "sql.system.citation_correct",
        "sql_list.system.precision",
        "sql_list.system.recall",
        "sql_list.system.total_correct",
        "anomaly.system.citation_correct",
    ):
        out.append((f"heldout.{tail}", RUNS))
    out += [(f"kg_recomputed.{g}.{a}.{k}", OUTCOMES_NEXT) for g, a, k in KG_PENDING]
    out.append((MISMATCHES, OUTCOMES_NEXT))
    return out


READ_ERRORS = (
    OSError,
    ValueError,
    KeyError,
    ZeroDivisionError,
    OverflowError,
    RecursionError,
    EOFError,
    zlib.error,
    csv.Error,
)


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values)


# ---------------------------------------------------------------- readers


def _complete(rows: Iterable[dict[str, str]]) -> list[dict[str, str]]:
    """The rows, refused when one has fewer or more fields than the header."""
    out = []
    for row in rows:
        if None in row or None in row.values():
            raise ValueError("a row does not match the header")
        out.append(row)
    return out


def _csv_rows(path: Path) -> list[dict[str, str]]:
    with open(path, encoding="utf-8", newline="") as handle:
        return _complete(csv.DictReader(handle))


def _gz_csv_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with gzip.open(path, "rt", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        rows = _complete(reader)
        return list(reader.fieldnames or ()), rows


def _json_rows(path: Path) -> list[dict]:
    rows = []
    with open(path, encoding="utf-8", newline="") as handle:
        for line in handle:
            if line.strip():
                row = json.loads(line)
                if not isinstance(row, dict):
                    raise ValueError("not an object")
                rows.append(row)
    return rows


def _int(text: str | None) -> int:
    return int(float(text or 0))


def _kg_count(rows: Iterable[dict], level: str, arm: str, key: str, skip: str | None) -> str:
    group = [
        r
        for r in rows
        if r["level"] == level and r["arm"] == arm and (skip is None or r["relation"] != skip)
    ]
    if not group:
        raise KeyError(level)
    return f"{sum(1 for r in group if r[key] is True)}/{len(group)}"


PENDING_CLAIMS: tuple[Claim, ...] = tuple(
    Claim(name, TODO, source, None, None) for name, source in pending_names()
)


# ---------------------------------------------------------------- metrics


def numeric_match(answer: str, gold: float) -> bool:
    """True when any number in the answer (scaled words applied) is within 1% of the gold."""
    for match in NUMBER_RE.finditer(MARKER_RE.sub("", answer)):
        raw = match.group("num").rstrip(",")
        try:
            value = float(raw.replace(",", ""))
        except ValueError:
            continue
        word = match.group("scale")
        if word:
            value *= SCALES[word.lower()]
        if gold == 0:
            if value == 0:
                return True
        elif abs(value - gold) <= NUMERIC_TOLERANCE * abs(gold):
            return True
    return False


def percentile(values: Sequence[float], q: float) -> float:
    """Percentile q (0-100) with linear interpolation between the closest ranks."""
    if not values:
        raise ValueError("no values")
    ordered = sorted(values)
    h = (len(ordered) - 1) * q / 100
    low = math.floor(h)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (h - low)


def average_precision(labels: Sequence[int], scores: Sequence[float]) -> float:
    """Average precision; tied scores form one threshold."""
    positives = sum(1 for y in labels if y > 0)
    if positives == 0:
        return 0.0
    order = sorted(range(len(labels)), key=lambda i: -scores[i])
    total, hits, previous = 0.0, 0, 0.0
    for pos, i in enumerate(order):
        hits += 1 if labels[i] > 0 else 0
        if pos + 1 == len(order) or scores[order[pos + 1]] != scores[i]:
            recall = hits / positives
            total += (recall - previous) * hits / (pos + 1)
            previous = recall
    return total


def recall_at_k(ranks: Sequence[int], relevant: int, k: int) -> float:
    """Share of the relevant items found within the first k results."""
    return sum(1 for r in ranks if r <= k) / relevant


# ---------------------------------------------------------------- core


@dataclass(frozen=True)
class CoreRow:
    kind: str
    arm: str
    matched: bool | None
    cited: bool
    latency: int
    backoff: int


def _core_row(question: dict[str, str], run: dict[str, str]) -> CoreRow:
    gold = question["gold_number"]
    matched = None
    if gold != "":
        matched = run["outcome"] == "answered" and numeric_match(run["answer"], float(gold))
    cited = {c for c in run["cited_ids"].split(ID_SEPARATOR) if c}
    gold_ids = set(question["gold_ids"].split(ID_SEPARATOR)) if question["gold_ids"] else set()
    return CoreRow(
        kind=question["kind"],
        arm=run["arm"],
        matched=matched,
        cited=bool(cited & gold_ids),
        latency=_int(run["latency_ms"]),
        backoff=_int(run["backoff_429_ms"]),
    )


def _core_value(parts: list[str], rows: list[CoreRow]) -> str:
    kind = {"10k": "tenk"}.get(parts[1], parts[1])
    group = [r for r in rows if (r.kind, r.arm) == (kind, parts[2])]
    if not group:
        raise KeyError(parts[1])
    metric = parts[3]
    if metric == "numeric_match":
        numeric = [r for r in group if r.matched is not None]
        return f"{sum(1 for r in numeric if r.matched) / len(numeric):.3f}"
    hits = sum(1 for r in group if r.cited)
    if metric == "citation_correct":
        return f"{hits / len(group):.3f}" if kind == "tenk" else f"{hits}/{len(group)}"
    q = P50 if metric == "p50_ms" else P95
    return f"{percentile([r.latency for r in group], q):.0f}"


def core_values(root: Path) -> dict[str, str]:
    questions = {q["id"]: q for q in _csv_rows(root / QUESTIONS)}
    runs = _csv_rows(root / RUNS)
    latest = {(r["id"], r["arm"]): r for r in runs if r["id"] in questions}
    rows = [_core_row(questions[qid], run) for (qid, _arm), run in latest.items()]
    system = [r for r in rows if r.arm == "system"]
    if not runs:
        raise ValueError("no runs")
    versions = sorted({r["code_version"] for r in runs})
    out = {"core.code_version": ",".join(versions)}
    out["core.system.questions"] = str(len(system))
    excl = [r.latency - r.backoff for r in system]
    out["core.system.p95_excl_429_s"] = f"{percentile(excl, P95) / MS_PER_S:.1f}"
    for claim in CLAIMS:
        if claim.source == RUNS and claim.name not in out:
            out[claim.name] = _core_value(claim.name.split("."), rows)
    return out


# ---------------------------------------------------------------- knowledge graph


def kg_values(root: Path) -> dict[str, str]:
    rows = _json_rows(root / OUTCOMES)
    out = {}
    for claim in CLAIMS:
        if claim.source == OUTCOMES:
            _, level, arm, key = claim.name.split(".")
            skip = UNROUTED_RELATION if level.endswith(UNROUTED_RELATION) else None
            out[claim.name] = _kg_count(rows, level.split("_")[0], arm, key, skip)
    return out


# ---------------------------------------------------------------- retrieval


def _mode_rows(rows: list[dict[str, str]], mode: str) -> list[dict[str, str]]:
    return [r for r in rows if r["mode"] == mode]


def _mean_recall(rows: list[dict[str, str]]) -> str:
    values = [
        recall_at_k(
            [int(x) for x in r["ranks"].split(RANK_SEPARATOR) if x], int(r["relevant"]), RECALL_K
        )
        for r in rows
    ]
    return f"{_mean(values):.3f}"


def retrieval_values(root: Path) -> dict[str, str]:
    rows = _csv_rows(root / QROWS)
    oracle, on, off = (_mode_rows(rows, m) for m in (MODE_ORACLE, MODE_ON, MODE_OFF))
    same = {r["row_id"] for r in on} == {r["row_id"] for r in off}
    return {
        "retrieval.test.same_rows.queries": str(len(on)) if same else "mismatch",
        "retrieval.test.filter_on.recall_at_5": _mean_recall(on),
        "retrieval.test.filter_off.recall_at_5": _mean_recall(off),
        "retrieval.test.oracle.recall_at_5": _mean_recall(oracle),
        "retrieval.test.oracle.queries": str(len(oracle)),
    }


# ---------------------------------------------------------------- RDL

RDL_MODELS = (
    ("rdl.test.gbdt.auprc", "b1_gbdt_seed"),
    ("rdl.test.gnn.auprc", "b2_gnn_seed"),
    ("rdl.test.rules.auprc", "b0_rules"),
)


def rdl_values(root: Path) -> dict[str, str]:
    fields, rows = _gz_csv_rows(root / DROWS)
    if not rows:
        raise ValueError("no rows")
    labels = [int(r["label"]) for r in rows]
    out = {}
    for name, prefix in RDL_MODELS:
        columns = [c for c in fields if c.startswith(prefix)]
        aps = [average_precision(labels, [float(r[c]) for r in rows]) for c in columns]
        out[name] = f"{_mean(aps):.3f}"
    return out


# ---------------------------------------------------------------- measure and main

SOURCES: tuple[tuple[str, Callable[[Path], dict[str, str]]], ...] = (
    (RUNS, core_values),
    (OUTCOMES, kg_values),
    (QROWS, retrieval_values),
    (DROWS, rdl_values),
)


def measure(root: Path) -> dict[str, str]:
    """Map each claim name to the value found in the files under root, or missing/unreadable."""
    got: dict[str, str] = {}
    for source, compute in SOURCES:
        names = [c.name for c in CLAIMS if c.source == source]
        try:
            got.update(compute(root))
        except FileNotFoundError:
            got.update({n: MISSING for n in names})
        except READ_ERRORS:
            got.update({n: UNREADABLE for n in names})
    return got


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Verify the headline results from per-row files.")
    parser.add_argument("--list", action="store_true", help="print the claims and exit")
    return parser


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    args = _parser().parse_args(argv)
    if args.list:
        for c in CLAIMS:
            print(f"{c.name}  expected={c.expected}  source={c.source}")
        for c in PENDING_CLAIMS:
            print(f"{c.name}  expected={c.expected}  source={c.source}  pending")
        print(SCOPE_NOTE)
        print(PENDING_NOTE)
        return 0
    got = measure(root)
    failed = 0
    for c in CLAIMS:
        value = got.get(c.name, UNREADABLE).encode("ascii", "backslashreplace").decode()
        ok = value == c.expected
        failed += 0 if ok else 1
        word = "PASS" if ok else "FAIL"
        print(f"{word} {c.name} expected={c.expected} got={value} source={c.source}")
    pending = pending_values(root)
    for c in PENDING_CLAIMS:
        value = pending[c.name].encode("ascii", "backslashreplace").decode()
        print(f"PENDING {c.name} expected={c.expected} got={value} source={c.source}")
    if failed:
        print(f"verify: {failed} of {len(CLAIMS)} claims fail")
    else:
        print(f"verify: all {len(CLAIMS)} claims pass")
    return 1 if failed else 0


def _cli() -> int:
    if not _parser().parse_args().list:
        try:
            _rules()
        except FileNotFoundError:
            print(RULES_MISSING, file=sys.stderr)
            return 2
        except OSError:
            print(RULES_UNREADABLE, file=sys.stderr)
            return 2
        except Exception:  # noqa: BLE001 - any failure of the rules file is reported, not shown
            print(RULES_BROKEN, file=sys.stderr)
            return 2
    return main()


if __name__ == "__main__":
    sys.exit(_cli())
