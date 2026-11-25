"""Knowledge-graph questions for held-out companies, with the tails that count as an answer."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from atlas_kv import kg2kv
from atlas_kv.api import Triple

TEMPLATES: dict[str, tuple[str, str, str]] = {
    "operates_in_sector": (
        "Which sector does {name} operate in?",
        "What industry is {name} in?",
        "In which sector is {name} classified?",
    ),
    "supplied_by": (
        "Who are the suppliers of {name}?",
        "Which vendors supply {name}?",
        "Name a vendor that {name} buys from.",
    ),
    "pays_late_to": (
        "Which vendors does {name} pay late?",
        "Which suppliers does {name} usually pay after the due date?",
        "To which vendors is {name} a late payer?",
    ),
    "shares_vendor_with": (
        "Which companies share vendors with {name}?",
        "Which companies have common suppliers with {name}?",
        "Name a company that uses the same vendors as {name}.",
    ),
}


@dataclass(frozen=True)
class KGQuestion:
    """One question about a company; any tail in `gold` is a correct answer."""

    id: str
    relation: str
    head: str
    ticker: str | None
    question: str
    gold: tuple[str, ...]


def build_questions(triples: list[Triple], held_out: bool = True) -> list[KGQuestion]:
    """One question per template for each (company, relation) group on the chosen side."""
    groups: dict[tuple[str, str | None, str], set[str]] = {}
    for triple in triples:
        relation = triple.relation.value
        if relation in TEMPLATES and kg2kv.is_held_out(triple.head) == held_out:
            groups.setdefault((triple.head, triple.ticker, relation), set()).add(triple.tail)
    found = [
        KGQuestion(
            id=f"{relation}:{ticker or head}:{index}",
            relation=relation,
            head=head,
            ticker=ticker,
            question=template.format(name=head),
            gold=tuple(sorted(tail for tail in tails if tail)),
        )
        for (head, ticker, relation), tails in groups.items()
        for index, template in enumerate(TEMPLATES[relation])
    ]
    return sorted(found, key=lambda item: item.id)


def template_index(question_id: str) -> int:
    """The template number at the end of a question id."""
    return int(question_id.rsplit(":", 1)[1])


def gold_found(gold: tuple[str, ...], text: str) -> bool:
    """True when any gold value occurs in `text`, ignoring case."""
    lowered = text.casefold()
    return any(value.casefold() in lowered for value in gold if value)


def load_triples(path: Path) -> list[Triple]:
    """Read the knowledge-graph triples file."""
    import pyarrow.parquet as pq

    rows = pq.read_table(path).to_pylist()
    return [Triple(**row) for row in rows]
