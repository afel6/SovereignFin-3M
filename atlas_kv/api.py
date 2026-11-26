"""Public interface of the knowledge graph: triples and fact lookup."""

import re
from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator

from atlas_kv.schema import Relation

# Raised by stand-ins for a lookup that has no knowledge graph behind it.
LOOKUP_NOT_IMPLEMENTED = "Knowledge-graph lookup is not available."
KG_NOT_BUILT = "The knowledge graph is not built: run `uv run python -m atlas_kv build`."
KG_MISMATCH = (
    "The knowledge graph files are unreadable or do not match: "
    "run `uv run python -m atlas_kv build` again."
)
_NUMBER_WORDS = re.compile(
    r"(?<![a-z])(?:thousand|million|billion|trillion)s?(?![a-z])", re.IGNORECASE
)
_SHARES_VENDOR = re.compile(
    r"\b(shares?|sharing|shared|common|same)\s+(\w+\s+){0,2}(vendors?|suppliers?)\b"
    r"|\b(vendors?|suppliers?)\s+in\s+common\b"
)
_PAYS_LATE = re.compile(
    r"\b(pay|pays|paid|paying)\s+(\w+\s+){0,2}late\b|\blate\s+(payers?|payments?)\b"
    r"|\bafter\s+(the\s+)?due\s+date\b|\boverdue\b|\bpast[- ]due\b"
)
_SECTOR = re.compile(r"\b(sectors?|industry|industries)\b")
_COMPETES = re.compile(r"\b(competitors?|competes?|competing|rivals?)\b")
_SUPPLIED_BY = re.compile(
    r"\b(suppl(y|ies|ied|ier|iers|ying)|vendors?"
    r"|(buy|buys|bought|purchase|purchases|purchased|source|sources|sourced)\s+from)\b"
)


def asked_relations(query: str) -> frozenset[str]:
    """Return the relations the query asks about, or an empty set when it names none."""
    text = query.casefold()
    found = set()
    if _SHARES_VENDOR.search(text):
        found.add("shares_vendor_with")
    if _PAYS_LATE.search(text):
        found.add("pays_late_to")
    if _SECTOR.search(text):
        found.add("operates_in_sector")
    if _COMPETES.search(text):
        found.add("competes_with")
    if not found & {"shares_vendor_with", "pays_late_to"} and _SUPPLIED_BY.search(text):
        found.add("supplied_by")
    return frozenset(found)


def _is_numeric(text: str) -> bool:
    """True when the text, ignoring magnitude words, has a digit and no letter."""
    rest = _NUMBER_WORDS.sub("", text)
    return any(c.isdigit() for c in rest) and not any(c.isalpha() for c in rest)


class Triple(BaseModel):
    """One knowledge-graph statement with its provenance."""

    head: str
    relation: Relation
    tail: str
    ticker: str | None
    source: Literal["synthetic_db", "tenk", "reference"]
    source_id: str
    confidence: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
    extractor: str

    @field_validator("tail")
    @classmethod
    def _tail_not_numeric(cls, tail: str) -> str:
        if _is_numeric(tail):
            raise ValueError("tail must be a non-numeric string")
        return tail


class Fact(BaseModel):
    """A fact returned by lookup."""

    head: str
    relation: str
    tail: str
    source: str
    score: float


class KGNotBuiltError(NotImplementedError):
    """The knowledge-graph files are missing or do not match each other: run the build."""


def lookup(query: str, tickers: list[str] | None = None, k: int = 8) -> list[Fact]:
    """Return the k facts that best match the query, optionally limited to tickers.

    When the query asks about relations, only facts of those relations are candidates.

    k < 1 or a blank query gives [] without reading anything. Raises KGNotBuiltError when the
    knowledge graph is not built or its files do not match.
    """
    if k < 1 or not query.strip():
        return []
    from atlas_kv import index

    return index.search(index.get_index(index.KG_DIR), query, tickers, k, asked_relations(query))
