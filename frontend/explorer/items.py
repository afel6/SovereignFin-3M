"""Item builders of the answer explorer: replies, benchmark rows and live knowledge-graph rows."""

from __future__ import annotations

import ast
import itertools
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

LIST_SEPARATOR = ";"
TENK = "tenk"
KIND_ORDER = {TENK: 0, "sql": 1, "anomaly": 2}
UNKNOWN_KIND_RANK = len(KIND_ORDER)
BENCH_ARMS = ("system", "baseline")
KG_ARMS = ("kg_on", "kg_off")
LEVEL_LIVE = "live"


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _split(value: str) -> list[str]:
    return [part for part in value.split(LIST_SEPARATOR) if part]


def _none_if_empty(value: str) -> str | None:
    return value if value != "" else None


def _reply_kind(route: list[str]) -> str:
    for kind in ("kg", "anomaly", "sql"):
        if kind in route:
            return kind
    return "tenk"


def _item(item_id: str, kind: str, origin: str, question: str, ticker: str | None,
          answers: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:  # fmt: skip
    """One recorded question; extra sets relation, gold_*, recorded_at or commit."""
    base: dict[str, Any] = {
        "relation": None,
        "gold_values": [],
        "gold_answer": None,
        "gold_number": None,
        "gold_ids": [],
        "recorded_at": None,
        "commit": None,
    }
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
        "numeric_match": None,
        "citation_correct": None,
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


def reply_items(path: Path) -> list[dict[str, Any]]:
    return [_reply_item(p) for p in sorted(path.glob("*.json"), key=lambda p: p.name)]


def _verdicts(
    row: dict[str, str],
    gold_number: str,
    gold_ids: list[str],
    numeric_match: Callable[[str, float], bool],
) -> tuple[bool | None, bool]:
    """The numeric-match and citation-correct verdicts of one benchmark run row."""
    if gold_number == "":
        matched = None
    else:
        matched = row["outcome"] == "answered" and numeric_match(row["answer"], float(gold_number))
    return matched, bool(set(_split(row["cited_ids"])) & set(gold_ids))


def _bench_answer(
    row: dict[str, str], question: dict[str, str], numeric_match: Callable[[str, float], bool]
) -> dict[str, Any]:
    matched, cited = _verdicts(
        row, question["gold_number"], _split(question["gold_ids"]), numeric_match
    )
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
        "numeric_match": matched,
        "citation_correct": cited,
    }


def bench_items(
    questions: list[dict[str, str]],
    runs: list[dict[str, str]],
    numeric_match: Callable[[str, float], bool],
) -> list[dict]:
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
            [
                _bench_answer(last[(q["id"], a)], q, numeric_match)
                for a in BENCH_ARMS
                if (q["id"], a) in last
            ],
            gold_answer=_none_if_empty(q["gold_answer"]),
            gold_number=_none_if_empty(q["gold_number"]),
            gold_ids=_split(q["gold_ids"]),
        )
        for q in ordered
    ]


def templates(path: Path) -> dict[str, tuple[str, ...]]:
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
        "numeric_match": None,
        "citation_correct": None,
    }


def kg_items(
    outcomes: list[dict[str, Any]],
    texts: dict[str, tuple[str, ...]],
    tickers: list[dict],
    gold: dict[str, list[str]],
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
        question = texts[relation][int(index)].format(name=names.get(key, key))
        items.append(
            _item(
                qid,
                "kg",
                "kg_live",
                question,
                key if key in names else None,
                [_kg_answer(last[(qid, a)]) for a in KG_ARMS if (qid, a) in last],
                relation=relation,
                gold_values=list(gold[qid]),
            )
        )
    return items
