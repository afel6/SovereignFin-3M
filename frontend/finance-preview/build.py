"""Build index.html, the static preview of the finance dashboards, from src/ and data.json.

The page inlines its styles, scripts and data, so it loads no other file and needs no server.
Run: uv run python frontend/finance-preview/build.py
"""

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE / "src"
DATA = HERE / "data.json"
PAGE = HERE / "index.html"
STYLES = ("style.css", "pages.css")
SCRIPTS = ("facts.js", "kit.js", "pages.js", "review.js", "ask.js", "app.js")


def _text(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8").strip() + "\n"


def _data() -> str:
    """data.json on one line that cannot close the script element it sits in."""
    data = json.loads(DATA.read_text(encoding="utf-8"))
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def page() -> str:
    """The whole page as text."""
    styles = "".join(_text(name) for name in STYLES)
    scripts = "".join(_text(name) for name in SCRIPTS)
    markup = _text("icons.html") + _text("frame.html")
    return f"""<!doctype html>
<html lang="en" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#0B1122">
<link rel="icon" href="data:,">
<title>Overview | SovereignFin</title>
<style>
{styles}</style>
</head>
<body>
{markup}<script type="application/json" id="rows">{_data()}</script>
<script>
'use strict';
{scripts}</script>
</body>
</html>
"""


if __name__ == "__main__":
    text = page()
    PAGE.write_text(text, encoding="utf-8", newline="\n")
    print(f"Wrote {PAGE.name}: {len(text.encode('utf-8'))} bytes")
