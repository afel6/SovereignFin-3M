"""Answers written from evidence texts: database routes and the hits of anomaly questions.

The answer is built from the evidence texts themselves, so it computes no number of its own.
Anomaly hits come first, each source with its own quota, so database rows never take their place.
A checked answer to a question the anomaly rule matches always quotes stored anomaly hits when
the evidence holds some.
"""

from collections.abc import Callable, Mapping, Sequence

from orchestrator import guard_out, routing
from orchestrator.chart import SOURCE_ORDER
from orchestrator.evidence import is_scope_item
from orchestrator.state import DraftDict, Evidence, Result

TEMPLATE_MAX_ITEMS = 5
REST_IN_CHART = "The rest are in the chart."
SQL_LEAD = "Results from the synthetic ERP data."
ANOMALY_LEAD = "Highest stored anomaly scores in the synthetic ERP data."
FIRST_SOURCE = "anomaly"
DATABASE_SOURCES = frozenset({"sql", "anomaly"})
SECTION_BREAK = "\n\n"
HEADING_BREAK = "\n"
KG_PARTIAL = (
    "These are only the closest matches the knowledge graph returned, "
    "so the list may be incomplete."
)
MIN_KG_FACTS_FOR_PARTIAL = 2
_HEADER_SUFFIX = ":header"

Section = Sequence[tuple[str, Evidence]]


def _sentence(label: str, item: Evidence) -> str:
    text = item["text"]
    if text.endswith("."):
        text = text[:-1]
    return f"{text} [{label}]."


def _source(section: Section) -> str:
    return section[0][1]["source"]


def _has_rows(section: Section) -> bool:
    return any(not is_scope_item(item["id"]) for _, item in section)


def _sections(labels: Mapping[str, Evidence]) -> list[Section]:
    """Group the labelled items by source in label order, the anomaly section first."""
    groups: dict[str, list[tuple[str, Evidence]]] = {}
    for label, item in labels.items():
        groups.setdefault(item["source"], []).append((label, item))
    return sorted(groups.values(), key=lambda section: _source(section) != FIRST_SOURCE)


def _charted_source(sections: Sequence[Section]) -> str | None:
    """The source the chart shows: the first in chart order whose section holds rows."""
    rank = {source: n for n, source in enumerate(SOURCE_ORDER)}
    with_rows = [section for section in sections if _has_rows(section)]
    ranked = sorted(with_rows, key=lambda section: rank.get(_source(section), len(rank)))
    return _source(ranked[0]) if ranked else None


def _is_hit(item: Evidence) -> bool:
    return item["source"] == "anomaly" and not is_scope_item(item["id"])


def _is_tie_line(item: Evidence) -> bool:
    return item["source"] == "anomaly" and item["id"].endswith(_HEADER_SUFFIX)


def _lead(section: Section) -> list[str]:
    if _source(section) == "sql":
        return [SQL_LEAD]
    if any(_is_hit(item) for _, item in section):
        return [ANOMALY_LEAD]
    return []


def _quote(section: Section) -> tuple[list[str], bool]:
    """Quote every header and empty item and the first TEMPLATE_MAX_ITEMS others."""
    sentences: list[str] = []
    written = 0
    skipped = False
    for label, item in section:
        special = is_scope_item(item["id"])
        if not special and written >= TEMPLATE_MAX_ITEMS:
            skipped = True
            continue
        written += 0 if special else 1
        sentences.append(_sentence(label, item))
    return sentences, skipped


def template(labels: Mapping[str, Evidence]) -> DraftDict:
    """Write each source's lead, scope items and up to TEMPLATE_MAX_ITEMS rows as cited sentences.

    "The rest are in the chart." is added only when the charted source left rows unquoted.
    """
    sections = _sections(labels)
    charted = _charted_source(sections)
    sentences: list[str] = []
    rest_in_chart = False
    for section in sections:
        quoted, skipped = _quote(section)
        sentences += [*_lead(section), *quoted]
        rest_in_chart = rest_in_chart or (skipped and _source(section) == charted)
    if rest_in_chart:
        sentences.append(REST_IN_CHART)
    return {"outcome": "answered", "answer": " ".join(sentences)}


def _hits(labels: Mapping[str, Evidence]) -> list[tuple[str, Evidence]]:
    return [(label, item) for label, item in labels.items() if _is_hit(item)]


def _cites_any(result: Result, ids: set[str]) -> bool:
    return any(citation["id"] in ids for citation in result["citations"])


def _with_section(draft: DraftDict, labels: Mapping[str, Evidence]) -> DraftDict:
    """The draft up to its last citation, a blank line, the anomaly lead as a heading line, hits.

    Uncited draft text after the last citation is left out, so it is never checked against a hit.
    """
    own = [(label, item) for label, item in labels.items() if _is_tie_line(item) or _is_hit(item)]
    quoted, _ = _quote(own)
    cited = guard_out.through_last_citation(draft["answer"], labels)
    section = ANOMALY_LEAD + HEADING_BREAK + " ".join(quoted)
    return {"outcome": "answered", "answer": cited + SECTION_BREAK + section}


def with_anomaly_hits(
    result: Result,
    draft: DraftDict,
    labels: Mapping[str, Evidence],
    question: str,
    *,
    check: Callable[[DraftDict, Mapping[str, Evidence], str], Result] = guard_out.check,
) -> Result:
    """Make a checked answer to an anomaly question quote the stored hits it was given.

    A result that cites a hit, a refusal, a question the anomaly rule does not match and evidence
    without hits stay as they are. An answer citing no hit gets the anomaly section appended and
    is checked again; otherwise, or when that check fails, the database template answers alone.
    Either way the warnings of the first check are kept.
    """
    hit_ids = {item["id"] for _, item in _hits(labels)}
    if not hit_ids or result["outcome"] not in ("answered", "not_found"):
        return result
    if _cites_any(result, hit_ids) or not routing.ANOMALY_RULE.search(question.casefold()):
        return result
    if result["outcome"] == "answered":
        appended = check(_with_section(draft, labels), labels, question)
        if appended["outcome"] == "answered" and _cites_any(appended, hit_ids):
            return {**appended, "warnings": [*result["warnings"], *appended["warnings"]]}
    database = {label: item for label, item in labels.items() if item["source"] in DATABASE_SOURCES}
    fallback = check(template(database), database, question)
    return {**fallback, "warnings": [*result["warnings"], *fallback["warnings"]]}


def with_kg_partial(result: Result, kg_full: bool) -> Result:
    """Add the sentence that a knowledge-graph list may be incomplete.

    It is added to an answered result citing at least MIN_KG_FACTS_FOR_PARTIAL facts when the
    knowledge-graph lookup returned its full count, so more facts may exist; others stay as is.
    """
    facts = [c for c in result["citations"] if c["source"] == "kg"]
    if not kg_full or result["outcome"] != "answered" or len(facts) < MIN_KG_FACTS_FOR_PARTIAL:
        return result
    return {**result, "answer": result["answer"] + SECTION_BREAK + KG_PARTIAL}
