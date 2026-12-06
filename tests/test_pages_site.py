"""The demo site: the landing page names each page's recording; the site is only those pages."""

import importlib.util
import json
import re
from collections.abc import Iterable
from datetime import date
from pathlib import Path

from frontend.explorer.tests.conftest import read_data

ROOT = Path(__file__).resolve().parent.parent
LANDING = ROOT / ".github" / "pages" / "index.html"
WORKFLOW = ROOT / ".github" / "workflows" / "pages.yml"
EXPLORER = ROOT / "frontend" / "explorer" / "index.html"
APP_DATA = ROOT / "frontend" / "web" / "src" / "data"
FINANCE = ROOT / "frontend" / "finance-preview"
ISO_DAY = slice(0, 10)
REPO_URL = "https://github.com/afel6/SovereignFin-3M"
LANDING_URL = "https://afel6.github.io/SovereignFin-3M/"
NOTICE = (
    "<strong>Recorded answers, not a live API.</strong> This site is a static copy: "
    "no server runs behind it and no question you type reaches a model."
)
ICON = '<link rel="icon" href="data:,">'
LOADERS = ("<link", "<script", "src=", "@import", "url(")
SITE_COPIES = {
    ".github/pages/index.html": "_site/index.html",
    "frontend/explorer/index.html": "_site/explorer/index.html",
    "frontend/web/dist/index.html": "_site/app/index.html",
    "frontend/finance-preview/index.html": "_site/finance/index.html",
}
ASSEMBLE = [
    "set -euo pipefail",
    "mkdir -p _site/explorer _site/app _site/finance",
    *(f"cp {source} {target}" for source, target in SITE_COPIES.items()),
]
ACTIONS = ["checkout", "configure-pages", "upload-pages-artifact", "deploy-pages"]
PERMISSIONS = [
    ["contents: read"],
    ["contents: read", "pages: read"],
    ["pages: write", "id-token: write"],
]


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _item(href: str) -> str:
    """The landing page's one list item that links to href."""
    found = re.findall(rf'<li><a href="{href}">.*?</li>', _read(LANDING), re.DOTALL)
    assert len(found) == 1
    return found[0]


def _named_recordings(item: str) -> dict[str, set[str]]:
    """Each commit a list item names, with the days that follow it."""
    clauses = re.findall(r"\bcommit (\w+)(.*?)(?=\bcommit |\Z)", item, re.DOTALL)
    return {commit: set(re.findall(r"\d{4}-\d{2}-\d{2}", rest)) for commit, rest in clauses}


def _recordings(pairs: Iterable[tuple[str, str | None]]) -> dict[str, set[str]]:
    """Days per commit; an answer with no recorded time adds its commit only."""
    rows = list(pairs)
    return {
        commit: {when[ISO_DAY] for at, when in rows if at == commit and when is not None}
        for commit, _ in rows
    }


def _blocks(key: str) -> list[tuple[str, list[str]]]:
    """Every `key:` of the workflow: its inline value and the lines indented under it."""
    pattern = rf"^( *)(?:- )?{key}:(.*)\n((?:(?:\1 +\S.*| *)\n)*)"
    found = re.findall(pattern, _read(WORKFLOW), re.MULTILINE)
    return [
        (value.strip(), [line.strip() for line in body.splitlines() if line.strip()])
        for _, value, body in found
    ]


def test_landing_names_the_explorer_recording() -> None:
    # catches the two commits given to each other's answers, or a wrong number of replies
    item = _item("explorer/")
    data = read_data(_read(EXPLORER))
    replies = [entry for entry in data["items"] if entry["origin"] == "reply"]
    recorded = data["recorded"]
    pairs = [(recorded["commit"], day) for day in recorded["dates"]]
    pairs += [(reply["commit"], reply["recorded_at"]) for reply in replies]
    assert _named_recordings(item) == _recordings(pairs)
    (commit,) = {reply["commit"] for reply in replies}
    assert f"and {len(replies)} full replies recorded at commit {commit} on " in item


def test_landing_names_the_app_recordings() -> None:
    # catches the snapshot's code version given to the agent answers, or their commits left out
    item = _item("app/")
    snapshot = json.loads(_read(APP_DATA / "snapshot.json"))
    answers = json.loads(_read(APP_DATA / "recorded.json"))["answers"]
    made = f"generated on {snapshot['generated_at'][ISO_DAY]} from code {snapshot['code_version']}"
    assert f"the dashboard on the recorded snapshot {made}" in item
    pairs = [(answer["commit"], answer["recorded_at"]) for answer in answers]
    assert _named_recordings(item) == _recordings(pairs)


def test_landing_says_recorded_and_loads_nothing() -> None:
    # catches a landing page without the notice, or one that loads a font, a script or a tracker
    assert ICON in _read(LANDING)
    landing = _read(LANDING).replace(ICON, "")
    assert NOTICE in landing
    assert [token for token in LOADERS if token in landing.lower()] == []
    links = set(re.findall(r'href="([^"]+)"', landing))
    assert links == {"explorer/", "app/", "finance/", REPO_URL, f"{REPO_URL}#run-it-from-scratch"}


def test_pages_declare_an_empty_icon() -> None:
    # catches a page without the tag: the browser then asks the site origin for /favicon.ico (404)
    assert [page for page in SITE_COPIES if ICON not in _read(ROOT / page)] == []


def test_site_is_exactly_the_four_pages() -> None:
    # catches any other command (cp -r, rsync, a second run step) and an upload of another folder
    assert _blocks("run") == [("|", ASSEMBLE)]
    assert _blocks("path") == [("_site/", [])]
    assert all((ROOT / source).is_file() for source in SITE_COPIES)


def test_workflow_runs_for_main_and_one_deployment_at_a_time() -> None:
    # catches another trigger or branch, and another concurrency group, setting or level
    assert _blocks("on") == [("", ["push:", "branches: [main]", "workflow_dispatch:"])]
    assert _blocks("push") == [("", ["branches: [main]"])]
    assert _blocks("concurrency") == [("", ["group: pages", "cancel-in-progress: false"])]
    assert "\nconcurrency:\n" in _read(WORKFLOW)


def test_workflow_pins_actions_and_keeps_least_privilege() -> None:
    # catches a tag instead of a full commit SHA, a wider permission and any use of a secret
    workflow = _read(WORKFLOW)
    uses = [value for value, _ in _blocks("uses")]
    pinned = [rf"actions/{name}@[0-9a-f]{{40}} # v\d+\.\d+\.\d+" for name in ACTIONS]
    assert len(uses) == len(pinned)
    assert all(re.fullmatch(*pair) for pair in zip(pinned, uses, strict=True))
    assert _blocks("permissions") == [("", lines) for lines in PERMISSIONS]
    assert workflow.count("uses:") == len(ACTIONS)
    assert "secrets" not in workflow


# The finance dashboards preview: one page built from src/ and the data.json it inlines.
FINANCE_PAGE = FINANCE / "index.html"
FINANCE_DATA = FINANCE / "data.json"
PREVIEW_LABEL = (
    "Preview: figures read once from the demo database (synthetic payables, real company names) "
    "as of 31 Dec 2023; not connected to a server; the live dashboards are planned."
)
FIXED_SET = "answers a fixed set of questions"
DATA_SCRIPT = re.compile(r'<script type="application/json" id="rows">(.*?)</script>', re.DOTALL)
STYLE = re.compile(r"<style>(.*?)</style>", re.DOTALL)
URL = re.compile(r"\b[a-z][\w+.-]*://[^\s\"'<>)`]*", re.IGNORECASE)
# fmt: off
NETWORK = (
    "fetch(", "XMLHttpRequest", "WebSocket", "EventSource", "sendBeacon", "Worker(",
    "serviceWorker", "import(", "@import", "src=", "srcset", "<link", "<iframe", "<img", "<object",
    "<embed", "<audio", "<video", "<source", "window.open",
)
# fmt: on
BANNED_WORDS = re.compile(
    r"accuracy|auprc|score|confidence|fraud"
    r"|\b(?:gpt|llama|nemotron|mistral|mixtral|qwen|gemma|gemini|claude|deepseek|ollama"
    r"|xgboost|lightgbm|catboost|graphsage|gnn)\b",
    re.IGNORECASE,
)
# A dollar amount (not "$1", a group in a script's replacement string), and a number of 1,000 or
# more with or without separators that is not part of a name, a colour or a dollar amount.
MONEY = re.compile(r"\$(?!\d\b)\d[\d,]*(?:\.\d+)?[KMB]?")
LARGE = re.compile(r"(?<![\w#.,$])(?:\d{1,3}(?:,\d{3})+|\d{4,})(?:\.\d+)?")
# The only figures the scripts write themselves: calendar years in dates and questions, the
# approval limit of the split-payment check and the Peloton case the Ask answer opens.
YEARS = {"2021", "2022", "2023"}
NAMED_IN_DATA = {"10000", "121286"}


def _as_of() -> str:
    day = date.fromisoformat(json.loads(_read(FINANCE_DATA))["meta"]["as_of"])
    return f"{day.day} {day:%b %Y}"


def _plain(figure: str) -> str:
    return figure.removeprefix("$").replace(",", "")


def test_landing_lists_the_finance_preview() -> None:
    # catches the item missing or renamed, and a date other than the one its figures were read on
    item = _item("finance/")
    assert item.startswith('<li><a href="finance/">Finance dashboards (preview)</a>: ')
    assert f"as of {_as_of()}" in item


def test_finance_preview_says_it_is_a_preview_on_every_page() -> None:
    # catches the label missing, changed or hidden, drawn inside the page area the scripts redraw or
    # left out of the menu sheet that covers the page on a phone, a missing link back to the landing
    # page, and a label date other than the data's
    page = _read(FINANCE_PAGE)
    frame = page[page.index('<div class="app">') : page.index('<main id="main"')]
    sheet = page[page.index('<dialog id="sheet"') : page.index("</dialog>")]
    linked = f'{PREVIEW_LABEL} <a href="{LANDING_URL}">'
    assert f'<p class="preview">{linked}' in frame
    assert f'<p class="foot">{linked}' in sheet
    assert f"as of {_as_of()};" in PREVIEW_LABEL
    assert FIXED_SET in page


def test_finance_preview_makes_no_network_request() -> None:
    # catches a web font, a CDN script or style, an image, a frame and a script call to a server
    page = _read(FINANCE_PAGE)
    assert set(URL.findall(page)) <= {LANDING_URL, REPO_URL}
    assert [token for token in NETWORK if token in page.replace(ICON, "")] == []
    assert [style for style in STYLE.findall(page) if "url(" in style] == []


def test_finance_preview_has_no_banned_word() -> None:
    # catches an accuracy figure, a score, a confidence, "fraud" or a model name, in data too
    assert BANNED_WORDS.findall(_read(FINANCE_PAGE)) == []


def test_finance_preview_figures_come_from_data_json() -> None:
    # catches stale inlined data, and a figure typed into a script or the markup (such as $78.3M
    # or a copied total) instead of read from data.json
    page = _read(FINANCE_PAGE)
    inlined = DATA_SCRIPT.findall(page)
    assert len(inlined) == 1
    assert json.loads(inlined[0]) == json.loads(_read(FINANCE_DATA))
    code = STYLE.sub("", DATA_SCRIPT.sub("", page))
    figures = {_plain(figure) for figure in MONEY.findall(code) + LARGE.findall(code)}
    assert figures - YEARS <= NAMED_IN_DATA
    assert NAMED_IN_DATA <= {_plain(figure) for figure in LARGE.findall(_read(FINANCE_DATA))}


def test_finance_preview_build_reproduces_the_page() -> None:
    # catches a hand edit of index.html, and src/ or data.json changed without a rebuild
    spec = importlib.util.spec_from_file_location("finance_preview_build", FINANCE / "build.py")
    assert spec is not None and spec.loader is not None
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    assert build.page().encode("utf-8") == FINANCE_PAGE.read_bytes()
