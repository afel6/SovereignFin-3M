"""The demo site: the landing page names each page's recording; the site is only those pages."""

import errno
import importlib.util
import json
import re
import shutil
from collections.abc import Iterable
from datetime import date
from pathlib import Path
from types import ModuleType

import pytest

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
# The dead end the Ask page had before it could reach the agent, and what replaces it offline
FIXED_SET = "This mock answers a fixed set of questions."
FREE = "Free questions need the local server."
START = "uv run --env-file .env python -m orchestrator"
LIVE_ADDRESS = "http://127.0.0.1:8000/finance"
# The public tunnel to the live system the page asks on GitHub Pages (empty: recorded answers only)
TUNNEL = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
PAGES_API = re.compile(r"const PAGES_API = '([^']*)';")
COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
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
TIMING = re.compile(
    r"latenc|elapsed|response time|\b\d+(?:\.\d+)?\s?(?:ms|s|sec|secs|seconds?|milliseconds?)\b",
    re.IGNORECASE,
)
# A rule naming the label's class (the bar above each page, the menu sheet's foot) that hides it
RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")
LABEL_CLASS = re.compile(r"\.(?:preview|foot)(?![\w-])")
HIDE = ("display:none", "visibility:hidden")
# A dollar amount (not "$1", a group in a script's replacement string), and a number of 1,000 or
# more with or without separators that is not part of a name, a colour or a dollar amount.
MONEY = re.compile(r"\$(?!\d\b)\d[\d,]*(?:\.\d+)?[KMB]?")
LARGE = re.compile(r"(?<![\w#.,$])(?:\d{1,3}(?:,\d{3})+|\d{4,})(?:\.\d+)?")
# The only figures the scripts write themselves: calendar years in dates and questions, the
# approval limit of the split-payment check and the Peloton case the Ask answer opens.
YEARS = {"2021", "2022", "2023"}
NAMED_IN_DATA = {"10000", "121286"}
# Limits of the live mode: the question length (also the health check's limit in ms), the local
# server's port in the start instructions, and the ask limit in ms
NAMED_LIMITS = {"2000", "8000", "95000"}


def _as_of() -> str:
    day = date.fromisoformat(json.loads(_read(FINANCE_DATA))["meta"]["as_of"])
    return f"{day.day} {day:%b %Y}"


def _plain(figure: str) -> str:
    return figure.removeprefix("$").replace(",", "")


def _timing(page: str) -> list[str]:
    """Timing words and durations, outside the styles (they hold transition durations)."""
    return TIMING.findall(STYLE.sub("", page))


def _hidden_labels(css: str) -> list[str]:
    """Selectors of innermost rules that name the label's class and hide what they match."""
    return [
        selector.strip()
        for selector, body in RULE.findall(css)
        if LABEL_CLASS.search(selector)
        and any(hide in re.sub(r"\s", "", body).lower() for hide in HIDE)
    ]


def test_landing_lists_the_finance_preview() -> None:
    # catches the item missing or renamed, and a date other than the one its figures were read on
    item = _item("finance/")
    assert item.startswith('<li><a href="finance/">Finance dashboards (preview)</a>: ')
    assert f"as of {_as_of()}" in item


def test_finance_preview_says_it_is_a_preview_on_every_page() -> None:
    # catches the label missing or changed, hidden by a display:none or visibility:hidden rule that
    # names .preview or .foot, drawn inside the page area the scripts redraw or left out of the menu
    # sheet that covers the page on a phone, a missing link back to the landing page, and a label
    # date other than the data's
    page = _read(FINANCE_PAGE)
    frame = page[page.index('<div class="app">') : page.index('<main id="main"')]
    sheet = page[page.index('<dialog id="sheet"') : page.index("</dialog>")]
    linked = f'{PREVIEW_LABEL} <a href="{LANDING_URL}">'
    assert f'<p class="preview">{linked}' in frame
    assert f'<p class="foot">{linked}' in sheet
    assert f"as of {_as_of()};" in PREVIEW_LABEL
    assert [found for css in STYLE.findall(page) for found in _hidden_labels(css)] == []


def test_finance_hidden_label_check_reads_each_rule() -> None:
    # catches a check that misses a hiding rule inside @media, or one that blames another rule
    css = "@media (max-width:350px){.synth svg{display:none}.top,.preview{display: none}}"
    assert _hidden_labels(css) == [".top,.preview"]
    assert _hidden_labels("dialog .foot{visibility:hidden}") == ["dialog .foot"]
    assert _hidden_labels(".synth svg{display:none}.preview-x{display:none}") == []


def test_finance_ask_offline_says_how_to_ask_a_free_question() -> None:
    # catches the old dead end left anywhere, and a card for a free question without the start
    # command, the live address, the link to the app page's recorded agent (from disk and on Pages)
    # or the recorded label
    page = _read(FINANCE_PAGE)
    assert FIXED_SET not in page
    code = COMMENT.sub("", page)
    for words in (
        f"const FREE = '{FREE}';",
        "<p>${FREE}</p>",
        f"const START_SERVER = '{START}';",
        f"const LIVE_ADDRESS = '{LIVE_ADDRESS}';",
        "FROM_DISK ? '../web/dist/index.html' + hash"
        " : live && !ON_PAGES ? '/app' + hash : '../app/' + hash",
        "href=\"${appPage('#agent')}\">Open the app page’s recorded agent</a>",
        "Recorded demo answer",
    ):
        assert words in code, words


def test_finance_live_mode_asks_its_own_server_or_on_pages_only_the_tunnel() -> None:
    # catches a probe from disk, a probe on GitHub Pages with no tunnel set, a tunnel used off
    # Pages, a tunnel that is not an https trycloudflare.com origin, another health path or limit,
    # and a live label other than "Live: <host>"
    code = COMMENT.sub("", _read(FINANCE_PAGE))
    for words in (
        "const HEALTH_LIMIT_MS = 2000;",
        "const ON_PAGES = location.hostname.endsWith('.github.io');",
        "const API = ON_PAGES ? PAGES_API : '';",
        "const ASKS_SERVER = ['http:', 'https:'].includes(location.protocol)"
        " && (!ON_PAGES || API !== '');",
        "if (!ASKS_SERVER) return false;",
        "request('/health', { method: 'GET' }, HEALTH_LIMIT_MS)",
        "`Live: ${location.host} `",
    ):
        assert words in code, words
    (api,) = PAGES_API.findall(code)
    assert api == "" or TUNNEL.fullmatch(api), api


def test_finance_preview_requests_only_its_own_server() -> None:
    # catches a web font, a CDN script or style, an image, a second frame, a request to another
    # address or path, and a script call to a server other than through the one request helper
    page = _read(FINANCE_PAGE)
    urls = set(URL.findall(page))
    tunnels = {u for u in urls if TUNNEL.fullmatch(u)}
    assert len(tunnels) <= 1, tunnels
    assert urls - tunnels <= {LANDING_URL, REPO_URL, LIVE_ADDRESS}
    once = {"fetch(", "<iframe", "src="}
    markup = page.replace(ICON, "")
    assert [t for t in NETWORK if markup.count(t) != (1 if t in once else 0)] == []
    assert "fetch(API + path, { ...init, signal: ctl.signal })" in page
    assert re.findall(r"request\('([^']*)'", page) == ["/health", "/ask"]
    assert [style for style in STYLE.findall(page) if "url(" in style] == []


def test_finance_graph_page_frames_the_app_graph() -> None:
    # catches the frame missing, without its title or lazy loading, at another address than the app
    # page's graph-only view in the Console's theme, a full-screen link that replaces the Console
    # or keeps a handle on it, a lead line that still calls it the app page's graph, or another
    # height
    page = _read(FINANCE_PAGE)
    frame = '<iframe src="${src}" title="Interactive knowledge graph" loading="lazy"></iframe>'
    assert frame in page
    assert "const src = appPage(`?view=graph&theme=${S.t}#graph`);" in page
    full = '<a href="${src}" target="_blank" rel="noopener">Open the graph full screen</a>'
    assert full in page
    assert "The app page’s knowledge graph" not in page
    assert "height:min(72vh,760px)" in STYLE.findall(page)[0]


def test_finance_graph_page_picks_any_company_in_the_graph() -> None:
    # catches the graph page drawing Hilton whatever is picked, a picker that leaves the page's
    # company out of the link, and a company in the link that is not checked against the graph
    code = COMMENT.sub("", _read(FINANCE_PAGE))
    for words in (
        "co.value = list === 'graph' ? S.g : S.co;",
        "S.page === 'graph' ? { g: co.value } : { co: co.value }",
        "if (page === 'graph') s.set('g', n.g);",
        "Object.hasOwn(GRAPHS, x)",
        "const G = graphOf(S.g)",
    ):
        assert words in code, words
    assert "Hilton (example)" not in code
    assert "graph_hilton" not in code


def test_finance_graph_data_holds_every_company_and_its_links() -> None:
    # catches a company linked to one not in the graph, a first partner whose vendors in common
    # are not its own suppliers or not as many as counted, and Hilton missing
    graph = json.loads(_read(FINANCE_DATA))["graph"]
    vendors = {row[0] for row in graph["vendors"]["rows"]}
    rows = graph["companies"]["rows"]
    tickers = {row[0] for row in rows}
    assert "HLT" in tickers and len(tickers) == len(rows) > 1
    for ticker, _name, suppliers, shares, top in rows:
        own = {s[0] for s in suppliers}
        assert own <= vendors, ticker
        assert {s[0] for s in shares} <= tickers - {ticker}, ticker
        assert all(n >= 8 for _, n in shares), ticker
        assert len(top) == (shares[0][1] if shares else 0), ticker
        assert set(top) <= own, ticker


def test_landing_puts_the_finance_console_first_and_largest() -> None:
    # catches the old order, and the Console's item drawn no larger than the others
    landing = _read(LANDING)
    assert re.findall(r'<li><a href="([^"]+)">', landing) == ["finance/", "app/", "explorer/"]
    assert re.search(r"li:first-child > a \{[^}]*font-size: 1\.5rem", landing)


def test_finance_preview_has_no_banned_word() -> None:
    # catches an accuracy figure, a score, a confidence, "fraud" or a model name, in data too, and a
    # timing word or a duration outside the styles other than the live reply's own latency_ms
    page = _read(FINANCE_PAGE)
    assert BANNED_WORDS.findall(page) == []
    assert _timing(page.replace("latency_ms", "")) == []
    assert page.count("latency_ms") == 1  # shown once, in the live reply


def test_finance_timing_check_finds_durations() -> None:
    # catches a timing check that misses a duration or a timing word, or reads the styles
    for text in ("Answered in 1.2 s", "latency", "Response time", "250ms", "3 seconds"):
        assert _timing(text) != [], text
    assert _timing("<style>a{transition:opacity .2s}</style>") == []


def test_finance_preview_figures_come_from_data_json() -> None:
    # catches stale inlined data, a dollar amount or a number of 1,000 or more typed into a script
    # or the markup (such as $78.3M or a copied total) instead of read from data.json, and the
    # company count typed instead of counted
    page = _read(FINANCE_PAGE)
    inlined = DATA_SCRIPT.findall(page)
    assert len(inlined) == 1
    assert json.loads(inlined[0]) == json.loads(_read(FINANCE_DATA))
    code = STYLE.sub("", DATA_SCRIPT.sub("", page))
    figures = {_plain(figure) for figure in MONEY.findall(code) + LARGE.findall(code)}
    assert figures - YEARS <= NAMED_IN_DATA | NAMED_LIMITS
    assert NAMED_IN_DATA <= {_plain(figure) for figure in LARGE.findall(_read(FINANCE_DATA))}
    count = len(json.loads(_read(FINANCE_DATA))["companies"]["rows"])
    typed = re.compile(rf"(?<![\w.#$,]){count}(?![\w.]|,\d)")
    assert typed.findall(COMMENT.sub("", code)) == []


def _build_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("finance_preview_build", FINANCE / "build.py")
    assert spec is not None and spec.loader is not None
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    return build


def _finance_copy(folder: Path) -> Path:
    """A copy of what the build reads: src/ and data.json."""
    shutil.copytree(FINANCE / "src", folder / "src")
    shutil.copy2(FINANCE_DATA, folder / "data.json")
    return folder


def _error_line(capsys: pytest.CaptureFixture[str], folder: Path) -> str:
    """The one line the build printed to stderr, with nothing on stdout."""
    out, err = capsys.readouterr()
    assert out == ""
    assert err.endswith("\n") and "\n" not in err[:-1]
    assert "Traceback" not in err and str(folder) not in err
    return err[:-1]


def _no_kit(folder: Path) -> None:
    (folder / "src" / "kit.js").unlink()


def _kit_as_folder(folder: Path) -> None:
    _no_kit(folder)
    (folder / "src" / "kit.js").mkdir()


def test_finance_preview_build_reproduces_the_page() -> None:
    # catches a hand edit of index.html, and src/ or data.json changed without a rebuild
    assert _build_module().page().encode("utf-8") == FINANCE_PAGE.read_bytes()


def test_finance_build_writes_the_page_into_the_folder_it_is_given(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # catches main() building from the module's own folder, or writing another page than page()
    build = _build_module()
    folder = _finance_copy(tmp_path)
    assert build.main(folder) == 0
    out, err = capsys.readouterr()
    assert (out.startswith("Wrote index.html: "), err) == (True, "")
    assert (folder / "index.html").read_text(encoding="utf-8") == build.page(folder)


@pytest.mark.parametrize(
    ("breaks", "line"),
    [(_no_kit, "build: src/kit.js not found"), (_kit_as_folder, "build: src/kit.js is a folder")],
)
def test_finance_build_names_a_src_file_it_cannot_read(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], breaks, line: str
) -> None:
    # catches a stack trace, a second line or a temp path instead of one line naming the file
    folder = _finance_copy(tmp_path)
    breaks(folder)
    assert _build_module().main(folder) == 1
    assert _error_line(capsys, folder) == line


def test_finance_build_names_a_file_it_may_not_read(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # catches a stack trace when reading is denied, or the wrong reason for it
    build = _build_module()
    folder = _finance_copy(tmp_path)
    read_text = Path.read_text

    def denied(path: Path, *args: object, **kwargs: object) -> str:
        if path.name == "kit.js":
            raise PermissionError(errno.EACCES, "Permission denied", str(path))
        return read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", denied)
    assert build.main(folder) == 1
    assert _error_line(capsys, folder) == "build: src/kit.js permission denied"


def test_finance_build_points_at_invalid_json(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # catches a stack trace for an edited data.json, or a message without its line and column
    folder = _finance_copy(tmp_path)
    bad = '{\n  "meta": ,\n}\n'
    (folder / "data.json").write_text(bad, encoding="utf-8")
    with pytest.raises(json.JSONDecodeError) as caught:
        json.loads(bad)
    where = f"{caught.value.msg} at line {caught.value.lineno}, column {caught.value.colno}"
    assert _build_module().main(folder) == 1
    assert _error_line(capsys, folder) == f"build: data.json is not valid JSON: {where}"


def test_finance_build_names_a_page_it_cannot_write(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # catches a stack trace when index.html cannot be written (POSIX and Windows raise other errors)
    folder = _finance_copy(tmp_path)
    (folder / "index.html").mkdir()
    assert _build_module().main(folder) == 1
    assert _error_line(capsys, folder).startswith("build: index.html ")
