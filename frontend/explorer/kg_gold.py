"""Write the gold values of the live knowledge-graph questions next to the explorer page.

Reads the knowledge-graph triples, rebuilds the questions and saves the gold tails of the
questions asked live, so the page can be rebuilt without the triples file.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evaluation.kg.questions import KGQuestion, build_questions, load_triples  # noqa: E402
from frontend.explorer import build_data, items  # noqa: E402

TRIPLES = "data/kg/kg_triples.parquet"
OUT = build_data.KG_GOLD
JSON_INDENT = 1


def gold_values(questions: Iterable[KGQuestion], live_ids: Iterable[str]) -> dict[str, list[str]]:
    """The gold tails of every live question id; an id with no question is a KeyError."""
    by_id = {q.id: q for q in questions}
    return {qid: list(by_id[qid].gold) for qid in live_ids}


def _live_ids(path: Path) -> list[str]:
    rows = build_data.jsonl_rows(path)
    return sorted({r["question_id"] for r in rows if r["level"] == items.LEVEL_LIVE})


def snapshot(root: Path) -> dict[str, Any]:
    """The gold snapshot of the live questions, with the triples file it came from."""
    live = build_data.read_input(root, build_data.OUTCOMES, _live_ids)
    triples = root / TRIPLES
    digest = build_data.derived(TRIPLES, lambda: hashlib.sha256(triples.read_bytes()).hexdigest())
    questions = build_data.derived(TRIPLES, lambda: build_questions(load_triples(triples)))
    try:
        gold = gold_values(questions, live)
    except KeyError as err:
        message = f"no knowledge-graph question {err.args[0]} in {TRIPLES}"
        raise build_data.BuildError(message) from None
    return {"gold": gold, "sha256": digest, "source": TRIPLES}


def _fail(message: str) -> int:
    print(f"kg_gold: {message}", file=sys.stderr)
    return 1


def main(argv: list[str] | None = None, root: Path = build_data.ROOT) -> int:
    """Write kg_gold.json; return the exit code."""
    argparse.ArgumentParser(description="Save the live KG question gold values.").parse_args(argv)
    if not (root / TRIPLES).exists():
        return _fail(f"missing input {TRIPLES} (build it with: uv run python -m atlas_kv build)")
    try:
        snap = snapshot(root)
        text = json.dumps(snap, ensure_ascii=True, indent=JSON_INDENT, sort_keys=True) + "\n"
        build_data.write_text(root / OUT, text)
    except build_data.BuildError as err:
        return _fail(str(err))
    except OSError:
        return _fail(f"cannot write {OUT}")
    print(f"wrote {OUT}: {len(snap['gold'])} questions")
    return 0


if __name__ == "__main__":
    sys.exit(main())
