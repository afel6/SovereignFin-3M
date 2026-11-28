"""Shared stand-ins for the knowledge-graph evaluation tests (not collected)."""

from atlas_kv.kg2kv import is_held_out
from evaluation.kg.questions import KGQuestion

CANDIDATES = ["Acme", "Umbrella", "Wayne", "Globex", "Initech", "Hooli", "Stark", "Wonka"]
HELD = next(name for name in CANDIDATES if is_held_out(name))
KEPT = next(name for name in CANDIDATES if not is_held_out(name))
SECTOR = "Information Technology"
SECTOR_Q = "Which sector does Apple Inc. operate in?"
OUTCOME_KEYS = [
    "level",
    "question_id",
    "relation",
    "arm",
    "outcome",
    "route",
    "evidence_hit",
    "answer_hit",
    "error",
    "attempts",
    "citations",
    "kg_relations",
    "kg_facts",
    "citation_texts",
    "answer",
    "question",
    "head",
    "ticker",
    "gold",
    "latency_ms",
    "citation_sources",
    "citation_tickers",
    "evidence",
    "lenient_evidence_hit",
    "lenient_answer_hit",
    "previous",
]


def question(relation="operates_in_sector", qid=None, text=SECTOR_Q, gold=(SECTOR,)) -> KGQuestion:
    return KGQuestion(qid or f"{relation}:AAPL:0", relation, "Apple Inc.", "AAPL", text, gold)
