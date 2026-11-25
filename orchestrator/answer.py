"""Answers for routes that use only the ERP database or stored anomaly scores.

The answer is built from the evidence texts themselves, so it computes no number of its own.
"""

from collections.abc import Mapping

from orchestrator.evidence import is_scope_item
from orchestrator.state import DraftDict, Evidence

TEMPLATE_MAX_ITEMS = 5
REST_IN_CHART = "The rest are in the chart."
SQL_LEAD = "Results from the synthetic ERP data."
ANOMALY_LEAD = "Highest stored anomaly scores in the synthetic ERP data."
_EMPTY_SUFFIX = ":empty"


def _sentence(label: str, item: Evidence) -> str:
    text = item["text"]
    if text.endswith("."):
        text = text[:-1]
    return f"{text} [{label}]."


def _has_anomaly_hits(labels: Mapping[str, Evidence]) -> bool:
    return any(
        item["source"] == "anomaly" and not item["id"].endswith(_EMPTY_SUFFIX)
        for item in labels.values()
    )


def _leads(labels: Mapping[str, Evidence]) -> list[str]:
    leads = []
    if any(item["source"] == "sql" for item in labels.values()):
        leads.append(SQL_LEAD)
    if _has_anomaly_hits(labels):
        leads.append(ANOMALY_LEAD)
    return leads


def template(labels: Mapping[str, Evidence]) -> DraftDict:
    """Write header and empty items plus up to TEMPLATE_MAX_ITEMS others as cited sentences."""
    sentences = _leads(labels)
    written = 0
    skipped = False
    for label, item in labels.items():
        special = is_scope_item(item["id"])
        if not special and written >= TEMPLATE_MAX_ITEMS:
            skipped = True
            continue
        written += 0 if special else 1
        sentences.append(_sentence(label, item))
    if skipped:
        sentences.append(REST_IN_CHART)
    return {"outcome": "answered", "answer": " ".join(sentences)}
