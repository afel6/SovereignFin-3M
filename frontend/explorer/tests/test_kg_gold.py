"""Tests of the knowledge-graph gold snapshot writer."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from evaluation.kg.questions import KGQuestion
from frontend.explorer import build_data, kg_gold

PARQUET_BYTES = b"not really parquet\x00\x01"
LIVE_IDS = ["rel_a:AAA:0", "rel_b:BBB:1"]
MISSING_TRIPLES = (
    "kg_gold: missing input data/kg/kg_triples.parquet "
    "(build it with: uv run python -m atlas_kv build)\n"
)


def _question(qid: str, gold: tuple[str, ...]) -> KGQuestion:
    return KGQuestion(qid, "rel", "Head", None, f"Question {qid}?", gold)


QUESTIONS = [
    _question("rel_a:AAA:0", ("zeta", "alpha")),
    _question("rel_b:BBB:1", ("one",)),
    _question("rel_c:CCC:0", ("retrieval only",)),
    _question("rel_d:DDD:0", ("unused",)),
]


def _outcome(level: str, qid: str, arm: str) -> str:
    return json.dumps({"level": level, "question_id": qid, "arm": arm})


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    triples = tmp_path / kg_gold.TRIPLES
    triples.parent.mkdir(parents=True)
    triples.write_bytes(PARQUET_BYTES)
    outcomes = tmp_path / build_data.OUTCOMES
    outcomes.parent.mkdir(parents=True)
    rows = [
        _outcome("live", LIVE_IDS[0], "kg_on"),
        _outcome("live", LIVE_IDS[1], "kg_on"),
        _outcome("retrieval", "rel_c:CCC:0", "kg_on"),
    ]
    outcomes.write_text("\n".join(rows) + "\n", encoding="utf-8")
    (tmp_path / kg_gold.OUT).parent.mkdir(parents=True)
    monkeypatch.setattr(kg_gold, "load_triples", lambda path: [path])
    monkeypatch.setattr(kg_gold, "build_questions", lambda triples: QUESTIONS)
    return tmp_path


def test_gold_values_picks_only_live_ids_in_gold_order() -> None:
    # catches gold values sorted, deduplicated, or taken for non-live questions
    got = kg_gold.gold_values(QUESTIONS, LIVE_IDS)
    assert got == {"rel_a:AAA:0": ["zeta", "alpha"], "rel_b:BBB:1": ["one"]}


def test_gold_values_unknown_live_id_raises_key_error() -> None:
    # catches a live id without a question that is skipped or given an empty list
    with pytest.raises(KeyError, match="nope:X:0"):
        kg_gold.gold_values(QUESTIONS, ["nope:X:0"])


def test_main_writes_snapshot(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # catches a wrong file format, hash, source, count line or exit code
    assert kg_gold.main([], root=root) == 0
    out = capsys.readouterr()
    assert out.out == "wrote frontend/explorer/kg_gold.json: 2 questions\n"
    assert out.err == ""
    want = {
        "gold": {"rel_a:AAA:0": ["zeta", "alpha"], "rel_b:BBB:1": ["one"]},
        "sha256": hashlib.sha256(PARQUET_BYTES).hexdigest(),
        "source": "data/kg/kg_triples.parquet",
    }
    text = json.dumps(want, ensure_ascii=True, indent=1, sort_keys=True) + "\n"
    assert (root / kg_gold.OUT).read_bytes().decode("utf-8") == text


def test_snapshot_reads_the_triples_file_under_root(root: Path) -> None:
    # catches a snapshot that reads the triples from the repository instead of the given root
    got = kg_gold.snapshot(root)
    assert got["sha256"] == hashlib.sha256(PARQUET_BYTES).hexdigest()
    assert got["gold"]["rel_b:BBB:1"] == ["one"]


def test_missing_triples_is_one_friendly_line(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # catches a traceback, or a written file, when the triples file is absent
    (root / kg_gold.TRIPLES).unlink()
    assert kg_gold.main([], root=root) == 1
    out = capsys.readouterr()
    assert (out.out, out.err) == ("", MISSING_TRIPLES)
    assert not (root / kg_gold.OUT).exists()


def test_missing_outcomes_is_one_friendly_line(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # catches a traceback when the outcomes file is absent
    (root / build_data.OUTCOMES).unlink()
    assert kg_gold.main([], root=root) == 1
    out = capsys.readouterr()
    assert (out.out, out.err) == ("", "kg_gold: missing input evaluation/kg/outcomes.jsonl\n")
    assert not (root / kg_gold.OUT).exists()


def test_live_id_without_question_is_one_friendly_line(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # catches a KeyError traceback, or a partial file, for a live id with no question
    monkeypatch.setattr(kg_gold, "build_questions", lambda triples: QUESTIONS[:1])
    assert kg_gold.main([], root=root) == 1
    out = capsys.readouterr()
    want = "kg_gold: no knowledge-graph question rel_b:BBB:1 in data/kg/kg_triples.parquet\n"
    assert (out.out, out.err) == ("", want)
    assert not (root / kg_gold.OUT).exists()


@pytest.mark.needs_data
def test_committed_snapshot_equals_a_fresh_one() -> None:
    # catches a committed kg_gold.json that no longer matches the local triples
    committed: dict[str, Any] = json.loads(
        (build_data.ROOT / build_data.KG_GOLD).read_text(encoding="utf-8")
    )
    assert committed == kg_gold.snapshot(build_data.ROOT)
