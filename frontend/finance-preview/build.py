"""Build index.html, the static preview of the finance dashboards, from src/ and data.json.

The page inlines its styles, scripts and data, so it loads no other file and needs no server.
Run: uv run python frontend/finance-preview/build.py
A file that cannot be read or written, or a data.json that is not valid JSON, ends the run with one
line naming the file and exit code 1.
"""

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = "data.json"
PAGE = "index.html"
STYLES = ("style.css", "pages.css")
SCRIPTS = ("facts.js", "kit.js", "live.js", "pages.js", "review.js", "ask.js", "app.js")


def _text(folder: Path, name: str) -> str:
    return (folder / "src" / name).read_text(encoding="utf-8").strip() + "\n"


def _data(folder: Path) -> str:
    """data.json on one line that cannot close the script element it sits in."""
    data = json.loads((folder / DATA).read_text(encoding="utf-8"))
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def page(folder: Path = HERE) -> str:
    """The whole page as text, from folder/src and folder/data.json."""
    styles = "".join(_text(folder, name) for name in STYLES)
    scripts = "".join(_text(folder, name) for name in SCRIPTS)
    markup = _text(folder, "icons.html") + _text(folder, "frame.html")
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
{markup}<script type="application/json" id="rows">{_data(folder)}</script>
<script>
'use strict';
{scripts}</script>
</body>
</html>
"""


def _shown(folder: Path, filename: str | None) -> str:
    """The file named relative to the build folder, so no full path is printed."""
    path = Path(filename or "")
    try:
        return path.relative_to(folder).as_posix()
    except ValueError:
        return path.name


def _reason(err: OSError) -> str:
    if isinstance(err, FileNotFoundError):
        return "not found"
    # Windows raises PermissionError, not IsADirectoryError, when it opens a folder
    if isinstance(err, IsADirectoryError) or (err.filename and Path(err.filename).is_dir()):
        return "is a folder"
    return "permission denied"


def main(folder: Path = HERE) -> int:
    """Write folder/index.html; return the exit code."""
    try:
        text = page(folder)
        (folder / PAGE).write_text(text, encoding="utf-8", newline="\n")
    except (FileNotFoundError, IsADirectoryError, PermissionError) as err:
        print(f"build: {_shown(folder, err.filename)} {_reason(err)}", file=sys.stderr)
        return 1
    except json.JSONDecodeError as err:
        where = f"{err.msg} at line {err.lineno}, column {err.colno}"
        print(f"build: {DATA} is not valid JSON: {where}", file=sys.stderr)
        return 1
    print(f"Wrote {PAGE}: {len(text.encode('utf-8'))} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
