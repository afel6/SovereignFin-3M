"""Tests of the static explorer page: what it loads, its hosting rules, its data shape."""

from __future__ import annotations

import re
from typing import Any

import pytest

from frontend.explorer import build_data
from frontend.explorer.tests.conftest import without_data

# fmt: off
BANNED = (
    "fetch(", "XMLHttpRequest", "WebSocket", "EventSource", "sendBeacon", "innerHTML",
    "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function", "import(",
    "<iframe", "<object", "<embed", "<form", " download", "alert(", "confirm(", "prompt(",
    "window.print", "localStorage",
)
# fmt: on
ALLOWED_HOSTS = ("fonts.googleapis.com", "fonts.gstatic.com")
MAX_PAGE_BYTES = 2 * 1024 * 1024


@pytest.mark.parametrize("token", BANNED)
def test_page_has_no_banned_token(page_text: str, token: str) -> None:
    # catches network access, HTML injection sinks or dialogs added to the page script
    assert token not in without_data(page_text)


def test_page_loads_only_allowed_hosts(page_text: str) -> None:
    # catches a script, image or stylesheet from any other host, or any data: URL but the empty icon
    body = without_data(page_text)
    urls = re.findall(r'(?:src|href)\s*=\s*"([^"]*)"', body)
    urls += re.findall(r"url\(\s*['\"]?([^)'\"]*)", body)
    urls += re.findall(r"@import\s+(?:url\()?['\"]?([^)'\";\s]*)", body)
    for url in (u for u in urls if not u.startswith("#") and u != "data:,"):
        host = re.sub(r"^https?://", "", url).split("/")[0]
        assert host in ALLOWED_HOSTS, url


def test_page_is_a_fragment(page_text: str) -> None:
    # catches a full html document, which the host would nest
    assert not re.search(r"<(!doctype|html|head|body)[\s>]", page_text, re.IGNORECASE)
    assert page_text.startswith("<title>")
    assert '<meta name="claude:viewport-fit-sides" content="cover">' in page_text


def test_page_declares_utf8_early_and_language(page_text: str) -> None:
    # catches a charset declared late or after the style block, and a wrapper without a language
    meta = '<meta charset="utf-8">'
    lines = page_text.split("\n")
    assert lines[0] == "<title>SovereignFin-3M recorded answers</title>"
    assert lines[1] == meta
    assert page_text.encode("utf-8").index(meta.encode()) + len(meta) <= 1024
    assert page_text.index(meta) < page_text.index("<style>")
    assert '<div class="page" lang="en">' in page_text


def test_page_theme_blocks(page_text: str) -> None:
    # catches missing light/dark theme blocks
    assert re.search(r"^:root \{", page_text, re.MULTILINE)
    media = page_text.index("@media (prefers-color-scheme: dark)")
    assert ':root:not([data-theme="light"])' in page_text[media:]
    assert ':root[data-theme="dark"]' in page_text


def test_page_hash_links_are_plain(page_text: str) -> None:
    # catches non-ASCII or digit anchors
    for link in re.findall(r'href="(#[^"]*)"', page_text):
        assert re.fullmatch(r"#[a-z]+", link), link


def test_page_ascii_and_size(page_text: str) -> None:
    # catches non-ASCII text and an oversized page
    assert page_text.isascii()
    assert len(page_text.encode("utf-8")) < MAX_PAGE_BYTES


def test_markers_once(page_text: str) -> None:
    # catches duplicated markers or data scripts
    assert page_text.count("<!-- explorer-data:start -->") == 1
    assert page_text.count("<!-- explorer-data:end -->") == 1
    assert page_text.count('<script type="application/json" id="data">') == 1


STR_OR_NONE = ("ticker", "relation", "gold_answer", "gold_number", "recorded_at", "commit")
ITEM_KEYS = {"id", "kind", "origin", "question", "gold_ids", "answers", "gold_values", *STR_OR_NONE}
ANSWER_KEYS = {
    "arm", "outcome", "error", "answer", "route", "warnings", "latency_ms", "citations",
    "chart", "gold_hit", "numeric_match", "citation_correct",
}  # fmt: skip
CITATION_KEYS = {"id", "text", "source", "ticker"}
CHART_KEYS = {"chart_type", "title", "x_field", "y_fields", "data"}


def _opt_str(value: Any) -> bool:
    return value is None or isinstance(value, str)


def _list_of(value: Any, kind: type) -> bool:
    return isinstance(value, list) and all(isinstance(v, kind) for v in value)


def test_top_level_keys(page_data: dict[str, Any]) -> None:
    # catches a renamed or missing block the page reads
    assert set(page_data) == {"recorded", "items", "claims", "sizes", "limits"}


def test_items_shape(page_data: dict[str, Any]) -> None:
    # catches a missing or mistyped item field
    ids = [i["id"] for i in page_data["items"]]
    assert len(ids) == len(set(ids))
    for item in page_data["items"]:
        assert set(item) == ITEM_KEYS
        assert isinstance(item["id"], str)
        assert isinstance(item["question"], str)
        assert item["kind"] in {"tenk", "sql", "anomaly", "kg"}
        assert item["origin"] in {"benchmark", "kg_live", "reply"}
        assert all(_opt_str(item[k]) for k in STR_OR_NONE)
        assert _list_of(item["gold_ids"], str)
        assert _list_of(item["gold_values"], str)
        assert isinstance(item["answers"], list)


def _check_answer(ans: dict[str, Any]) -> None:
    assert set(ans) == ANSWER_KEYS
    assert ans["arm"] in {"system", "baseline", "kg_on", "kg_off"}
    assert isinstance(ans["outcome"], str)
    assert isinstance(ans["answer"], str)
    assert _opt_str(ans["error"])
    assert _opt_str(ans["latency_ms"])
    assert _list_of(ans["route"], str)
    assert ans["warnings"] is None or _list_of(ans["warnings"], str)
    assert ans["gold_hit"] is None or isinstance(ans["gold_hit"], bool)
    assert ans["numeric_match"] is None or isinstance(ans["numeric_match"], bool)
    assert ans["citation_correct"] is None or isinstance(ans["citation_correct"], bool)
    for cite in ans["citations"]:
        assert set(cite) == CITATION_KEYS
    chart = ans["chart"]
    if chart is not None:
        assert set(chart) == CHART_KEYS
        assert isinstance(chart["y_fields"], list)
        assert all(isinstance(r, dict) for r in chart["data"])


def test_answers_shape(page_data: dict[str, Any]) -> None:
    # catches a mistyped answer, citation or chart field
    for item in page_data["items"]:
        for ans in item["answers"]:
            _check_answer(ans)


def test_claims_sizes_limits_shape(page_data: dict[str, Any]) -> None:
    # catches a missing label/group or limit text
    for claim in page_data["claims"]:
        assert set(claim) == {"name", "value", "source", "group", "label"}
        assert all(isinstance(v, str) for v in claim.values())
    for size in page_data["sizes"]:
        assert all(isinstance(size[k], str) for k in ("label", "value", "source"))
    for limit in page_data["limits"]:
        assert all(isinstance(limit[k], str) for k in ("title", "text"))


# fmt: off
CHART_CLAIMS = (
    [f"core.10k.{a}.{m}" for a in ("system", "baseline")
     for m in ("numeric_match", "citation_correct", "p50_ms", "p95_ms")]
    + [f"core.{k}.system.{m}" for k in ("sql", "anomaly") for m in ("p50_ms", "p95_ms")]
    + [f"kg.retrieval.kg_{s}.evidence_hit" for s in ("on", "off")]
    + [f"kg.{k}.kg_{s}.answer_hit" for k in ("live", "live_without_pays_late_to")
       for s in ("on", "off")]
)
# fmt: on


@pytest.mark.parametrize("name", CHART_CLAIMS)
def test_chart_claims_exist(page_data: dict[str, Any], name: str) -> None:
    # catches a results chart reading a claim that is not in the data
    assert name in {c["name"] for c in page_data["claims"]}


CORE_RESULTS = "evaluation/core/results.md"
PAIRED_ROW = re.compile(
    r"^\| system minus baseline \| (\w+) \|(?: [^|]* \|){4} ([\d.]+) \| ([^|]+?) \|$", re.MULTILINE
)
ACCURACY_NOTE = re.compile(r"panel\('10-K accuracy by arm', [^`]*`([^`]*)`\)")
MCNEMAR_ALPHA = 0.05
NOTE_PHRASES = {
    ("numeric_match", "noise"): "Numeric match is the same within noise",
    ("citation_correct", "disagree"): "on citation the two paired tests disagree",
}


def _paired_reading(mcnemar_p: float, verdict: str) -> str:
    bootstrap_significant = verdict != "not significant"
    if bootstrap_significant != (mcnemar_p < MCNEMAR_ALPHA):
        return "disagree"
    return "significant" if bootstrap_significant else "noise"


def test_accuracy_note_follows_paired_verdicts(page_text: str) -> None:
    # catches the 10-K chart note reading a paired comparison differently from core/results.md
    results = (build_data.ROOT / CORE_RESULTS).read_text(encoding="utf-8")
    rows = PAIRED_ROW.findall(results)
    note = ACCURACY_NOTE.search(page_text)
    assert note is not None
    assert {metric for metric, _, _ in rows} == {"numeric_match", "citation_correct"}
    for metric, p_value, verdict in rows:
        assert NOTE_PHRASES[(metric, _paired_reading(float(p_value), verdict))] in note[1]
