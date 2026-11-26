"""Build the data blob of the answer explorer page.

Reads the committed benchmark and knowledge-graph rows, the recorded replies, the
headline claims of verify.py, and the README limits and data sizes, and writes one JSON
object into the data block of frontend/explorer/index.html. The same inputs give the
same bytes.
"""

from __future__ import annotations

import argparse
import ast
import csv
import importlib.util
import itertools
import json
import os
import re
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]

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
PAGE = "frontend/explorer/index.html"

# fmt: off
INPUTS: tuple[str, ...] = (
    QUESTIONS, RUNS, OUTCOMES, KG_QUESTIONS, TICKERS, VERIFY, README, CONTRACTS, RDL_RESULTS,
    KG_RESULTS, SAMPLES, PAGE,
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
LIST_SEPARATOR = ";"
DATE_LENGTH = 10
BYTES_PER_KB = 1024
LIMITS_HEADING = "### Known limitations"
BULLET_PREFIX = "- "
TITLE_PATTERN = re.compile(r"\*\*(.+?)\*\*")

TENK = "tenk"
KIND_ORDER = {TENK: 0, "sql": 1, "anomaly": 2}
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
UNKNOWN_KIND_RANK = len(KIND_ORDER)
BENCH_ARMS = ("system", "baseline")
KG_ARMS = ("kg_on", "kg_off")
LEVEL_LIVE = "live"
LEVEL_RETRIEVAL = "retrieval"

G_PROV = "Provenance"
G_10K = "10-K benchmark: system vs plain dense RAG"
G_DB = "Database questions (system)"
G_LAT = "Latency"
G_KG = "Knowledge graph on vs off"
G_RET = "Retrieval, 10-K test split"
G_RDL = "Anomaly detection, test AUPRC"

# fmt: off
CLAIM_LABELS: dict[str, tuple[str, str]] = {
    "core.code_version": (G_PROV, "Commit of every benchmark row"),
    "core.10k.system.numeric_match": (G_10K, "Numeric match, system (n={numeric})"),
    "core.10k.baseline.numeric_match": (G_10K, "Numeric match, plain dense RAG (n={numeric})"),
    "core.10k.system.citation_correct": (G_10K, "Citation correct, system (n={tenk})"),
    "core.10k.baseline.citation_correct": (G_10K, "Citation correct, plain dense RAG (n={tenk})"),
    "core.sql.system.citation_correct": (G_DB, "SQL, citation correct"),
    "core.anomaly.system.citation_correct": (G_DB, "Anomaly, citation correct (in-sample)"),
    "core.10k.system.p50_ms": (G_LAT, "10-K p50, system (ms)"),
    "core.10k.system.p95_ms": (G_LAT, "10-K p95, system (ms)"),
    "core.10k.baseline.p50_ms": (G_LAT, "10-K p50, plain dense RAG (ms)"),
    "core.10k.baseline.p95_ms": (G_LAT, "10-K p95, plain dense RAG (ms)"),
    "core.system.questions": (G_LAT, "System questions timed"),
    "core.system.p95_excl_429_s": (G_LAT, "All system questions p95, no rate-limit waits (s)"),
    "core.sql.system.p50_ms": (G_LAT, "SQL p50, system (ms)"),
    "core.sql.system.p95_ms": (G_LAT, "SQL p95, system (ms)"),
    "core.anomaly.system.p50_ms": (G_LAT, "Anomaly p50, system (ms)"),
    "core.anomaly.system.p95_ms": (G_LAT, "Anomaly p95, system (ms)"),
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


def _read(root: Path, rel: str, parse: Callable[[Path], Any]) -> Any:
    """Parse one input file or folder, turning every failure into a BuildError."""
    path = root / rel
    if not path.exists():
        raise BuildError(f"missing input {rel}")
    return _derived(rel, lambda: parse(path))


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
    return [{k: row[k] for k in OUTCOME_FIELDS} for row in _jsonl_rows(path)]


def _derived(rel: str, make: Callable[[], Any]) -> Any:
    """Run a step that reads values from the input rel; a bad value there is a BuildError."""
    try:
        return make()
    except READ_ERRORS:
        raise BuildError(f"cannot read {rel}") from None


def _jsonl_rows(path: Path) -> list[dict[str, Any]]:
    lines = _text(path).splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def _split(value: str) -> list[str]:
    return [part for part in value.split(LIST_SEPARATOR) if part]


def _none_if_empty(value: str) -> str | None:
    return value if value != "" else None


def _load_claims(path: Path) -> list[Any]:
    spec = importlib.util.spec_from_file_location(VERIFY_MODULE, path)
    if spec is None or spec.loader is None:
        raise ImportError(str(path))
    module = importlib.util.module_from_spec(spec)
    sys.modules[VERIFY_MODULE] = module
    try:
        spec.loader.exec_module(module)
        return list(module.CLAIMS)
    finally:
        sys.modules.pop(VERIFY_MODULE, None)


def _claims_block(claims: list[Any], questions: list[dict[str, str]]) -> list[dict[str, Any]]:
    tenk = [q for q in questions if q["kind"] == TENK]
    counts = {"tenk": len(tenk), "numeric": sum(1 for q in tenk if q["gold_number"])}
    out = []
    for c in claims:
        group, label = CLAIM_LABELS.get(c.name, (c.readme or OTHER_GROUP, c.name))
        label = label.format(**counts) if c.name in CLAIM_LABELS else label
        out.append({"name": c.name, "value": c.expected, "source": c.source, "group": group,
                    "label": label})  # fmt: skip
    return out


def _reply_kind(route: list[str]) -> str:
    for kind in ("kg", "anomaly", "sql"):
        if kind in route:
            return kind
    return "tenk"


def _item(item_id: str, kind: str, origin: str, question: str, ticker: str | None,
          answers: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:  # fmt: skip
    """One recorded question; extra sets relation, gold_*, recorded_at or commit."""
    base = {"relation": None, "gold_answer": None, "gold_number": None, "gold_ids": [],
            "recorded_at": None, "commit": None}  # fmt: skip
    if not extra.keys() <= base.keys():
        raise TypeError(sorted(extra.keys() - base.keys()))
    return {"id": item_id, "kind": kind, "origin": origin, "question": question,
            "ticker": ticker, **base, **extra, "answers": answers}  # fmt: skip


def _reply_item(path: Path) -> dict[str, Any]:
    sample = json.loads(_text(path))
    body = json.loads(sample["body"])
    cites = body["citations"]
    route = body["route"]
    answer = {
        "arm": "system",
        "outcome": body["outcome"],
        "error": None,
        "answer": body["answer"],
        "route": route,
        "warnings": body["warnings"],
        "latency_ms": str(body["latency_ms"]),
        "citations": [
            {"id": c["id"], "text": c["text"], "source": c["source"], "ticker": c["ticker"]}
            for c in cites
        ],
        "chart": body["chart"],
        "gold_hit": None,
    }
    tickers = [c["ticker"] for c in cites if c["ticker"] is not None]
    return _item(
        f"reply-{path.stem}",
        _reply_kind(route),
        "reply",
        sample["q"],
        tickers[0] if tickers else None,
        [answer],
        recorded_at=sample["recorded_at"],
        commit=sample["commit"],
    )


def _reply_items(path: Path) -> list[dict[str, Any]]:
    return [_reply_item(p) for p in sorted(path.glob("*.json"), key=lambda p: p.name)]


def _bench_answer(row: dict[str, str]) -> dict[str, Any]:
    return {
        "arm": row["arm"],
        "outcome": row["outcome"],
        "error": _none_if_empty(row["error"]),
        "answer": row["answer"],
        "route": _split(row["route"]),
        "warnings": _split(row["warnings"]),
        "latency_ms": _none_if_empty(row["latency_ms"]),
        "citations": [
            {"id": i, "text": None, "source": None, "ticker": None}
            for i in _split(row["cited_ids"])
        ],
        "chart": None,
        "gold_hit": None,
    }


def _bench_items(questions: list[dict[str, str]], runs: list[dict[str, str]]) -> list[dict]:
    last = {(r["id"], r["arm"]): r for r in runs}
    ordered = sorted(
        questions,
        key=lambda q: (
            KIND_ORDER.get(q["kind"], UNKNOWN_KIND_RANK),
            q["kind"],
            q["ticker"],
            q["id"],
        ),
    )
    return [
        _item(
            q["id"],
            q["kind"],
            "benchmark",
            q["question"],
            _none_if_empty(q["ticker"]),
            [_bench_answer(last[(q["id"], a)]) for a in BENCH_ARMS if (q["id"], a) in last],
            gold_answer=_none_if_empty(q["gold_answer"]),
            gold_number=_none_if_empty(q["gold_number"]),
            gold_ids=_split(q["gold_ids"]),
        )
        for q in ordered
    ]


def _templates(path: Path) -> dict[str, tuple[str, ...]]:
    for node in ast.parse(_text(path)).body:
        if isinstance(node, ast.Assign):
            names = [t.id for t in node.targets if isinstance(t, ast.Name)]
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names = [node.target.id]
        else:
            continue
        if "TEMPLATES" in names and node.value is not None:
            return ast.literal_eval(node.value)
    raise ValueError("no TEMPLATES")


def _kg_answer(row: dict[str, Any]) -> dict[str, Any]:
    pairs = itertools.zip_longest(row["citations"], row["citation_texts"])
    return {
        "arm": row["arm"],
        "outcome": row["outcome"],
        "error": row["error"],
        "answer": row["answer"],
        "route": row["route"],
        "warnings": None,
        "latency_ms": None,
        "citations": [{"id": i, "text": t, "source": None, "ticker": None} for i, t in pairs],
        "chart": None,
        "gold_hit": row["answer_hit"],
    }


def _kg_items(
    outcomes: list[dict[str, Any]], templates: dict[str, tuple[str, ...]], tickers: list[dict]
) -> list[dict[str, Any]]:
    names: dict[str, str] = {}
    for row in tickers:
        names.setdefault(row["ticker"], row["company_name"])
    live = [r for r in outcomes if r["level"] == LEVEL_LIVE]
    last = {(r["question_id"], r["arm"]): r for r in live}
    items = []
    for qid in sorted({r["question_id"] for r in live}):
        relation, rest = qid.split(":", 1)
        key, index = rest.rsplit(":", 1)
        question = templates[relation][int(index)].format(name=names.get(key, key))
        items.append(
            _item(
                qid,
                "kg",
                "kg_live",
                question,
                key if key in names else None,
                [_kg_answer(last[(qid, a)]) for a in KG_ARMS if (qid, a) in last],
                relation=relation,
            )
        )
    return items


def _pattern_size(pattern: str) -> Callable[[Path], str]:
    def extract(path: Path) -> str:
        found = re.search(pattern, _text(path))
        if found is None:
            raise ValueError("pattern not found")
        return found.group(1)

    return extract


def _count_rows(path: Path) -> str:
    return str(len(_csv_rows(path)))


def _distinct_tickers(path: Path) -> str:
    return str(len({r["ticker"] for r in _csv_rows(path)}))


def _level_count(level: str) -> Callable[[Path], str]:
    def extract(path: Path) -> str:
        rows = _jsonl_rows(path)
        return str(len({r["question_id"] for r in rows if r["level"] == level}))

    return extract


# fmt: off
SIZES: tuple[tuple[str, str, Callable[[Path], str]], ...] = (
    ("Companies (tickers)", TICKERS, _distinct_tickers),
    ("10-K Q/A snippets after cleaning", CONTRACTS, _pattern_size(r"(\d+) rows are kept")),
    ("Synthetic ERP transactions", RDL_RESULTS, _pattern_size(r"\d+% of (\d+)\)")),
    ("Synthetic vendors", KG_RESULTS, _pattern_size(r"of the (\d+) vendor names")),
    ("Benchmark questions", QUESTIONS, _count_rows),
    ("Benchmark asks recorded (both arms)", RUNS, _count_rows),
    ("Knowledge-graph questions (retrieval level)", OUTCOMES, _level_count(LEVEL_RETRIEVAL)),
    ("Knowledge-graph questions asked live", OUTCOMES, _level_count(LEVEL_LIVE)),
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
    questions = _read(root, QUESTIONS, _csv_fields(QUESTION_FIELDS))
    runs = _read(root, RUNS, _csv_fields(RUN_FIELDS))
    outcomes = _read(root, OUTCOMES, _jsonl_fields)
    templates = _read(root, KG_QUESTIONS, _templates)
    tickers = _read(root, TICKERS, _csv_fields(TICKER_FIELDS))
    claims = _claims_block(_read(root, VERIFY, _load_claims), questions)
    commit = next((c["value"] for c in claims if c["name"] == CODE_VERSION_CLAIM), None)
    items = (
        _read(root, SAMPLES, _reply_items)
        + _bench_items(questions, runs)
        + _derived(OUTCOMES, lambda: _kg_items(outcomes, templates, tickers))
    )
    sizes = [
        {"label": label, "value": _read(root, rel, extract), "source": rel}
        for label, rel, extract in SIZES
    ]
    dates = sorted({r["started_at"][:DATE_LENGTH] for r in runs})
    return {
        "recorded": {"commit": commit, "dates": dates},
        "items": items,
        "claims": claims,
        "sizes": sizes,
        "limits": _read(root, README, _limits),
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


def _write(page: Path, text: str) -> None:
    fd, tmp_name = tempfile.mkstemp(dir=page.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp_name, page)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    """Rebuild the data block of the explorer page; return the exit code."""
    parser = argparse.ArgumentParser(description="Write the explorer data into index.html.")
    parser.parse_args(argv)
    try:
        data = build(root)
        text = render(_read(root, PAGE, _text), data)
        _write(root / PAGE, text)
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
