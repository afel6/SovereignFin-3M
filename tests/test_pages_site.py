"""The demo site: the landing page names each page's recording; the site is only those pages."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LANDING = ROOT / ".github" / "pages" / "index.html"
WORKFLOW = ROOT / ".github" / "workflows" / "pages.yml"
EXPLORER = ROOT / "frontend" / "explorer" / "index.html"
SNAPSHOT = ROOT / "frontend" / "web" / "src" / "data" / "snapshot.json"
EXPLORER_DATA = re.compile(
    r'^<script type="application/json" id="data">(.*)</script>$', re.MULTILINE
)
ISO_DAY = slice(0, 10)
SITE_COPIES = {
    ".github/pages/index.html": "_site/index.html",
    "frontend/explorer/index.html": "_site/explorer/index.html",
    "frontend/web/dist/index.html": "_site/app/index.html",
}


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _explorer_data() -> dict:
    match = EXPLORER_DATA.search(_read(EXPLORER))
    assert match is not None, "explorer page has no data line"
    return json.loads(match.group(1))


def test_landing_names_the_explorer_recording() -> None:
    landing = _read(LANDING)
    data = _explorer_data()
    replies = [item for item in data["items"] if item["origin"] == "reply"]
    assert f"commit {data['recorded']['commit']}" in landing
    assert all(day in landing for day in data["recorded"]["dates"])
    assert f"{len(replies)} full replies" in landing
    assert all(f"commit {item['commit']}" in landing for item in replies)
    assert all(item["recorded_at"][ISO_DAY] in landing for item in replies)


def test_landing_names_the_app_snapshot() -> None:
    landing = _read(LANDING)
    snapshot = json.loads(_read(SNAPSHOT))
    made = f"generated on {snapshot['generated_at'][ISO_DAY]} from code {snapshot['code_version']}"
    assert made in landing


def test_site_is_the_three_pages_and_relative_links_name_them() -> None:
    copies = re.findall(r"^\s*cp (\S+) (\S+)$", _read(WORKFLOW), re.MULTILINE)
    assert dict(copies) == SITE_COPIES
    assert all((ROOT / source).is_file() for source in SITE_COPIES)
    links = set(re.findall(r'href="([^"]+)"', _read(LANDING)))
    assert {"explorer/", "app/"} <= links
    assert all(link.startswith("https://") for link in links - {"explorer/", "app/"})
