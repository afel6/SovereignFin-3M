"""Build the data blob of the answer explorer page.

Reads the committed benchmark and knowledge-graph rows, the recorded replies, the
headline claims of verify.py, the knowledge-graph gold snapshot kg_gold.json, and the
README limits and data sizes, and writes one JSON object, with per-answer numeric-match and
citation-correct verdicts for the benchmark answers, into the data block of
frontend/explorer/index.html. The same inputs give the same bytes.
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import os
import re
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from frontend.explorer import items  # noqa: E402

QUESTIONS = "evaluation/core/questions.csv"
RUNS = "evaluation/core/runs.csv"
OUTCOMES = "evaluation/kg/outcomes.jsonl"
KG_QUESTIONS = "evaluation/kg/questions.py"
TICKERS = "data_pipeline/reference/tickers.csv"
VERIFY = "verify.py"
README = "README.md"
CONTRACTS = "docs/contracts.md"
RDL_RESULTS = "evaluation/rdl/results.md"
KG_RESULTS = "evaluation/kg/results.md"
SAMPLES = "frontend/explorer/samples"
KG_GOLD = "frontend/explorer/kg_gold.json"
PAGE = "frontend/explorer/index.html"

# fmt: off
INPUTS: tuple[str, ...] = (
    QUESTIONS, RUNS, OUTCOMES, KG_QUESTIONS, TICKERS, VERIFY, README, CONTRACTS, RDL_RESULTS,
    KG_RESULTS, SAMPLES, KG_GOLD, PAGE,
)
READ_ERRORS = (
    OSError, UnicodeDecodeError, ValueError, KeyError, IndexError, TypeError, AttributeError,
    ImportError, csv.Error, SyntaxError,
)
# fmt: on

START_MARKER = "<!-- explorer-data:start -->"
END_MARKER = "<!-- explorer-data:end -->"
SCRIPT_TEMPLATE = '<script type="application/json" id="data">{blob}</script>'
BLOB_ESCAPES = (("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026"))

VERIFY_MODULE = "_explorer_verify"
CODE_VERSION_CLAIM = "core.code_version"
OTHER_GROUP = "Other"
DATE_LENGTH = 10
BYTES_PER_KB = 1024
LIMITS_HEADING = "### Known limitations"
BULLET_PREFIX = "- "
TITLE_PATTERN = re.compile(r"\*\*(.+?)\*\*")

# fmt: off
QUESTION_FIELDS = ("id", "kind", "question", "ticker", "gold_answer", "gold_number", "gold_ids")
RUN_FIELDS = (
    "id", "arm", "outcome", "error", "answer", "cited_ids", "route", "warnings", "latency_ms",
    "started_at",
)
OUTCOME_FIELDS = (
    "level", "question_id", "arm", "outcome", "error", "answer", "route", "citations",
    "citation_texts", "answer_hit",
)
TICKER_FIELDS = ("ticker", "company_name")
# fmt: on
LEVEL_RETRIEVAL = "retrieval"

G_PROV = "Provenance"
G_10K = "10-K benchmark: system vs plain dense RAG"
G_DB = "Database questions (system)"
G_LAT = "Latency"
G_KG = "Knowledge graph on vs off"
G_RET = "Retrieval, 10-K test split"
G_RDL = "Anomaly detection, test AUPRC"
# runs.csv also holds the two-source and held-out asks; these values cover questions.csv only
CORE_ROWS = "over the {core} system questions of questions.csv"
SQL_ROWS = "over the {sql} SQL questions of questions.csv"
ANOMALY_ROWS = "over the {anomaly} anomaly questions of questions.csv"
DB_KINDS = ("sql", "anomaly")

# fmt: off
CLAIM_LABELS: dict[str, tuple[str, str]] = {
    "core.code_version": (G_PROV, "Commit of every benchmark row"),
    "core.10k.system.numeric_match": (G_10K, "Numeric match, system (n={numeric})"),
    "core.10k.baseline.numeric_match": (G_10K, "Numeric match, plain dense RAG (n={numeric})"),
    "core.10k.system.citation_correct": (G_10K, "Citation correct, system (n={tenk})"),
    "core.10k.baseline.citation_correct": (G_10K, "Citation correct, plain dense RAG (n={tenk})"),
    "core.sql.system.citation_correct": (G_DB, f"SQL, citation correct, {SQL_ROWS}"),
    "core.anomaly.system.citation_correct": (
        G_DB, f"Anomaly, citation correct (in-sample), {ANOMALY_ROWS}",
    ),
    "core.10k.system.p50_ms": (G_LAT, "10-K p50, system (ms)"),
    "core.10k.system.p95_ms": (G_LAT, "10-K p95, system (ms)"),
    "core.10k.baseline.p50_ms": (G_LAT, "10-K p50, plain dense RAG (ms)"),
    "core.10k.baseline.p95_ms": (G_LAT, "10-K p95, plain dense RAG (ms)"),
    "core.system.questions": (G_LAT, "System questions of questions.csv timed"),
    "core.system.p95_excl_429_s": (G_LAT, f"p95 without rate-limit waits, {CORE_ROWS} (s)"),
    "core.sql.system.p50_ms": (G_LAT, f"SQL p50, system, {SQL_ROWS} (ms)"),
    "core.sql.system.p95_ms": (G_LAT, f"SQL p95, system, {SQL_ROWS} (ms)"),
    "core.anomaly.system.p50_ms": (G_LAT, f"Anomaly p50, system, {ANOMALY_ROWS} (ms)"),
    "core.anomaly.system.p95_ms": (G_LAT, f"Anomaly p95, system, {ANOMALY_ROWS} (ms)"),
    "kg.retrieval.kg_on.evidence_hit": (G_KG, "Gold value in the evidence, KG on"),
    "kg.retrieval.kg_off.evidence_hit": (G_KG, "Gold value in the evidence, KG off"),
    "kg.live.kg_on.answer_hit": (G_KG, "Gold value in the live answer, KG on"),
    "kg.live.kg_off.answer_hit": (G_KG, "Gold value in the live answer, KG off"),
    "kg.live_without_pays_late_to.kg_on.answer_hit": (G_KG, "Live, without pays_late_to, KG on"),
    "kg.live_without_pays_late_to.kg_off.answer_hit": (G_KG, "Live, without pays_late_to, KG off"),
    "retrieval.test.same_rows.queries": (G_RET, "Questions that name the company"),
    "retrieval.test.filter_on.recall_at_5": (G_RET, "Recall@5, ticker filter on"),
    "retrieval.test.filter_off.recall_at_5": (G_RET, "Recall@5, ticker filter off (same rows)"),
    "retrieval.test.oracle.recall_at_5": (G_RET, "Recall@5, dataset's own ticker (upper bound)"),
    "retrieval.test.oracle.queries": (G_RET, "Questions in the upper-bound row"),
    "rdl.test.gbdt.auprc": (G_RDL, "Gradient-boosted trees (stored scores)"),
    "rdl.test.gnn.auprc": (G_RDL, "Graph neural network"),
    "rdl.test.rules.auprc": (G_RDL, "Rules baseline"),
}
# fmt: on


class BuildError(Exception):
    """A build failure whose message is one friendly line."""


def read_input(root: Path, rel: str, parse: Callable[[Path], Any]) -> Any:
    """Parse one input file or folder, turning every failure into a BuildError."""
    path = root / rel
    if not path.exists():
        raise BuildError(f"missing input {rel}")
    return derived(rel, lambda: parse(path))


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _csv_rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _csv_fields(names: tuple[str, ...]) -> Callable[[Path], list[dict[str, str]]]:
    """A reader of the named columns; a missing column or a short row is a ValueError."""

    def parse(path: Path) -> list[dict[str, str]]:
        rows = [{k: row[k] for k in names} for row in _csv_rows(path)]
        if any(not isinstance(v, str) for row in rows for v in row.values()):
            raise ValueError("short row")
        return rows

    return parse


def _jsonl_fields(path: Path) -> list[dict[str, Any]]:
    return [{k: row[k] for k in OUTCOME_FIELDS} for row in jsonl_rows(path)]


def derived(rel: str, make: Callable[[], Any]) -> Any:
    """Run a step that reads values from the input rel; a bad value there is a BuildError."""
    try:
        return make()
    except READ_ERRORS:
        raise BuildError(f"cannot read {rel}") from None


def jsonl_rows(path: Path) -> list[dict[str, Any]]:
    lines = _text(path).splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def _load_verify(path: Path) -> tuple[list[Any], Callable[[str, float], bool]]:
    """The claims list and the numeric-match rule of verify.py."""
    spec = importlib.util.spec_from_file_location(VERIFY_MODULE, path)
    if spec is None or spec.loader is None:
        raise ImportError(str(path))
    module = importlib.util.module_from_spec(spec)
    sys.modules[VERIFY_MODULE] = module
    try:
        spec.loader.exec_module(module)
        return list(module.CLAIMS), module.numeric_match
    finally:
        sys.modules.pop(VERIFY_MODULE, None)


def _kg_gold(path: Path) -> dict[str, Any]:
    data = json.loads(_text(path))
    gold = {qid: list(values) for qid, values in data["gold"].items()}
    return {"gold": gold, "sha256": data["sha256"], "source": data["source"]}


def _check_gold(outcomes: list[dict[str, Any]], gold: dict[str, list[str]]) -> None:
    live = {r["question_id"] for r in outcomes if r["level"] == items.LEVEL_LIVE}
    for qid in sorted(live):
        if qid not in gold:
            raise BuildError(
                f"{KG_GOLD} has no gold values for {qid}; "
                "rerun: uv run python -m frontend.explorer.kg_gold"
            )


def _claims_block(claims: list[Any], questions: list[dict[str, str]]) -> list[dict[str, Any]]:
    tenk = [q for q in questions if q["kind"] == items.TENK]
    counts = {"tenk": len(tenk), "numeric": sum(1 for q in tenk if q["gold_number"])}
    counts |= {"core": len(questions)}
    counts |= {k: sum(1 for q in questions if q["kind"] == k) for k in DB_KINDS}
    out = []
    for c in claims:
        group, label = CLAIM_LABELS.get(c.name, (c.readme or OTHER_GROUP, c.name))
        label = label.format(**counts) if c.name in CLAIM_LABELS else label
        out.append({"name": c.name, "value": c.expected, "source": c.source, "group": group,
                    "label": label})  # fmt: skip
    return out


def _pattern_size(pattern: str) -> Callable[[Path], str]:
    def extract(path: Path) -> str:
        found = re.search(pattern, _text(path))
        if found is None:
            raise ValueError("pattern not found")
        return found.group(1)

    return extract


def _count_rows(path: Path) -> str:
    return str(len(_csv_rows(path)))


def _question_arm_pairs(path: Path) -> str:
    return str(len({(r["id"], r["arm"]) for r in _csv_rows(path)}))


def _distinct_tickers(path: Path) -> str:
    return str(len({r["ticker"] for r in _csv_rows(path)}))


def _level_count(level: str) -> Callable[[Path], str]:
    def extract(path: Path) -> str:
        rows = jsonl_rows(path)
        return str(len({r["question_id"] for r in rows if r["level"] == level}))

    return extract


# fmt: off
SIZES: tuple[tuple[str, str, Callable[[Path], str]], ...] = (
    ("Companies (tickers)", TICKERS, _distinct_tickers),
    ("10-K Q/A snippets after cleaning", CONTRACTS, _pattern_size(r"(\d+) rows are kept")),
    ("Synthetic ERP transactions", RDL_RESULTS, _pattern_size(r"\d+% of (\d+)\)")),
    ("Synthetic vendors", KG_RESULTS, _pattern_size(r"of the (\d+) vendor names")),
    ("Core benchmark questions", QUESTIONS, _count_rows),
    ("Benchmark answers recorded (one per question and arm)", RUNS, _question_arm_pairs),
    ("Knowledge-graph questions (retrieval level)", OUTCOMES, _level_count(LEVEL_RETRIEVAL)),
    ("Knowledge-graph questions asked live", OUTCOMES, _level_count(items.LEVEL_LIVE)),
)
# fmt: on


def _limits(path: Path) -> list[dict[str, str]]:
    lines = _text(path).splitlines()
    heads = [line.rstrip() for line in lines]
    if LIMITS_HEADING not in heads:
        raise BuildError(f"{README} has no Known limitations list")
    bullets: list[str] = []
    for line in lines[heads.index(LIMITS_HEADING) + 1 :]:
        if line.startswith("#"):
            break
        if line.startswith(BULLET_PREFIX):
            bullets.append(line[len(BULLET_PREFIX) :].strip())
        elif line.strip() and bullets:
            bullets[-1] = f"{bullets[-1]} {line.strip()}"
    if not bullets:
        raise BuildError(f"{README} has no Known limitations list")
    return [_limit(b.replace("`", "")) for b in bullets]


def _limit(bullet: str) -> dict[str, str]:
    found = TITLE_PATTERN.match(bullet)
    title, text = (found.group(1), bullet[found.end() :].strip()) if found else ("", bullet)
    return {"title": title, "text": text.replace("**", "")}


def build(root: Path) -> dict[str, Any]:
    """Collect the recorded replies, benchmark rows, claims, sizes and limits."""
    questions = read_input(root, QUESTIONS, _csv_fields(QUESTION_FIELDS))
    runs = read_input(root, RUNS, _csv_fields(RUN_FIELDS))
    outcomes = read_input(root, OUTCOMES, _jsonl_fields)
    templates = read_input(root, KG_QUESTIONS, items.templates)
    tickers = read_input(root, TICKERS, _csv_fields(TICKER_FIELDS))
    kg_gold = read_input(root, KG_GOLD, _kg_gold)
    derived(OUTCOMES, lambda: _check_gold(outcomes, kg_gold["gold"]))
    claim_list, numeric_match = read_input(root, VERIFY, _load_verify)
    claims = _claims_block(claim_list, questions)
    commit = next((c["value"] for c in claims if c["name"] == CODE_VERSION_CLAIM), None)
    page_items = (
        read_input(root, SAMPLES, items.reply_items)
        + derived(QUESTIONS, lambda: items.bench_items(questions, runs, numeric_match))
        + derived(OUTCOMES, lambda: items.kg_items(outcomes, templates, tickers, kg_gold["gold"]))
    )
    sizes = [
        {"label": label, "value": read_input(root, rel, extract), "source": rel}
        for label, rel, extract in SIZES
    ]
    dates = sorted({r["started_at"][:DATE_LENGTH] for r in runs})
    return {
        "recorded": {
            "commit": commit,
            "dates": dates,
            "kg_gold": {"source": kg_gold["source"], "sha256": kg_gold["sha256"]},
        },
        "items": page_items,
        "claims": claims,
        "sizes": sizes,
        "limits": read_input(root, README, _limits),
    }


def render(page_text: str, data: dict[str, Any]) -> str:
    """Return the page text with the data line between the markers replaced."""
    blob = json.dumps(data, ensure_ascii=True, separators=(",", ":"))
    for char, escaped in BLOB_ESCAPES:
        blob = blob.replace(char, escaped)
    no_markers = BuildError(f"{PAGE} has no data markers")
    start = page_text.find(START_MARKER)
    if start < 0:
        raise no_markers
    end = page_text.find(END_MARKER, start + len(START_MARKER))
    if end < 0:
        raise no_markers
    head_end = page_text.find("\n", start)
    tail_start = page_text.rfind("\n", 0, end) + 1
    if head_end < 0 or tail_start <= head_end:
        raise no_markers
    script = SCRIPT_TEMPLATE.format(blob=blob)
    return f"{page_text[:head_end]}\n{script}\n{page_text[tail_start:]}"


def write_text(path: Path, text: str) -> None:
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    """Rebuild the data block of the explorer page; return the exit code."""
    parser = argparse.ArgumentParser(description="Write the explorer data into index.html.")
    parser.parse_args(argv)
    try:
        data = build(root)
        text = render(read_input(root, PAGE, _text), data)
        write_text(root / PAGE, text)
    except BuildError as err:
        print(f"build_data: {err}", file=sys.stderr)
        return 1
    except OSError:
        print(f"build_data: cannot write {PAGE}", file=sys.stderr)
        return 1
    answers = sum(len(i["answers"]) for i in data["items"])
    kb = len(text.encode("utf-8")) // BYTES_PER_KB
    print(f"wrote {PAGE}: {len(data['items'])} questions, {answers} recorded answers, {kb} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
