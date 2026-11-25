"""Answers for routes that use only the ERP database or stored anomaly scores.

The answer is built from the evidence texts themselves, so it computes no number of its own.
Anomaly hits come first, each source with its own quota, so database rows never take their place.
"""

from collections.abc import Mapping, Sequence

from orchestrator.chart import SOURCE_ORDER
from orchestrator.evidence import is_scope_item
from orchestrator.state import DraftDict, Evidence

TEMPLATE_MAX_ITEMS = 5
REST_IN_CHART = "The rest are in the chart."
SQL_LEAD = "Results from the synthetic ERP data."
ANOMALY_LEAD = "Highest stored anomaly scores in the synthetic ERP data."
FIRST_SOURCE = "anomaly"
_EMPTY_SUFFIX = ":empty"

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


def _lead(section: Section) -> list[str]:
    if _source(section) == "sql":
        return [SQL_LEAD]
    if _source(section) == "anomaly" and any(
        not item["id"].endswith(_EMPTY_SUFFIX) for _, item in section
    ):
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
