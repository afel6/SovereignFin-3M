"""Count non-blank, non-comment, non-docstring Python lines of the product packages at a commit.

Usage: uv run --no-sync python -m docs.report.calc.sloc --commit 96bede0
Writes docs/report/calc/inputs/sloc.json, the measured size the build reads.
"""

import argparse
import ast
import io
import json
import subprocess
import sys
import tokenize
from pathlib import Path

from docs.report.calc.files import CalcError, write_error, write_text

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_OUT = Path(__file__).resolve().parent / "inputs" / "sloc.json"
PACKAGES = (
    "atlas_kv",
    "data_pipeline",
    "database",
    "frontend",
    "orchestrator",
    "rag_engine",
    "rdl_engine",
)
NOT_COUNTED = (
    "evaluation/ (benchmark harness), verify.py, verify_rules.py, scripts/, docs/, every tests/ "
    "folder, test_*.py, conftest.py, and the JavaScript of frontend/web"
)
UNIT = "SLOC (physical lines with code; blank, comment-only and docstring lines left out)"
NON_CODE = {
    tokenize.COMMENT,
    tokenize.NL,
    tokenize.NEWLINE,
    tokenize.INDENT,
    tokenize.DEDENT,
    tokenize.ENDMARKER,
    tokenize.ENCODING,
}


def _docstring_lines(tree: ast.AST) -> set[int]:
    lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            first = node.body[0] if node.body else None
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                if isinstance(first.value.value, str):
                    lines |= set(range(first.lineno, first.end_lineno + 1))
    return lines


def count_sloc(source: str) -> int:
    """Physical lines holding code, without blank, comment-only and docstring lines."""
    docs = _docstring_lines(ast.parse(source))
    lines: set[int] = set()
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type not in NON_CODE:
            lines |= set(range(token.start[0], token.end[0] + 1)) - docs
    return len(lines)


def is_counted(path: str) -> bool:
    """True for a .py file of a product package that is not a test file."""
    parts = path.split("/")
    name = parts[-1]
    if parts[0] not in PACKAGES or not name.endswith(".py") or "tests" in parts:
        return False
    return not (name.startswith("test_") or name == "conftest.py")


def measure(sources: dict[str, str]) -> dict[str, int]:
    """SLOC per package, packages in name order."""
    totals: dict[str, int] = {}
    for path, text in sorted(sources.items()):
        package = path.split("/")[0]
        totals[package] = totals.get(package, 0) + count_sloc(text)
    return dict(sorted(totals.items()))


def _git(*args: str) -> str:
    try:
        done = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, check=False)
    except OSError as err:
        raise CalcError(f"git could not be started ({err.strerror})") from err
    if done.returncode != 0:
        raise CalcError(f"git {args[0]} failed: {done.stderr.decode('utf-8', 'replace').strip()}")
    return done.stdout.decode("utf-8")


def git_sources(commit: str, roots: list[str]) -> dict[str, str]:
    """The text of every tracked file under the roots, as stored at the commit."""
    names = _git("ls-tree", "-r", "--name-only", commit, "--", *roots).splitlines()
    return {name: _git("show", f"{commit}:{name}") for name in names if name.endswith(".py")}


def short_sha(commit: str) -> str:
    """The abbreviated id of a commit."""
    return _git("rev-parse", "--short", commit).strip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--commit", default="HEAD")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    try:
        sources = {
            p: t for p, t in git_sources(args.commit, list(PACKAGES)).items() if is_counted(p)
        }
        packages = measure(sources)
        sha = short_sha(args.commit)
        record = {
            "value": sum(packages.values()),
            "unit": UNIT,
            "source": f"measured: uv run --no-sync python -m docs.report.calc.sloc --commit {sha}",
            "commit": sha,
            "files": len(sources),
            "packages": packages,
            "not_counted": NOT_COUNTED,
        }
        write_text(args.out, json.dumps(record, indent=2) + "\n")
    except CalcError as err:
        print(f"sloc: {err}")
        return 1
    except OSError as err:
        print(f"sloc: {write_error(err)}")
        return 1
    print(f"sloc: {record['value']} SLOC in {len(sources)} files at {sha}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
