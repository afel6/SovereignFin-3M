"""Shared fixtures of the explorer page tests."""

from __future__ import annotations

import csv
import json
import re
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from frontend.explorer import build_data

DATA_LINE = re.compile(r'^<script type="application/json" id="data">(.*)</script>$', re.MULTILINE)


def copy_inputs(dest: Path) -> Path:
    """Copy every input of the build from the repository into dest, keeping relative paths."""
    for rel in build_data.INPUTS:
        src = build_data.ROOT / rel
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, target)
        else:
            shutil.copy2(src, target)
    return dest


def read_csv(root: Path, rel: str) -> list[dict[str, str]]:
    with (root / rel).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def data_line(page_text: str) -> str:
    """The inner text of the single data script line."""
    found = DATA_LINE.findall(page_text)
    assert len(found) == 1
    return found[0]


def read_data(page_text: str) -> dict[str, Any]:
    return json.loads(data_line(page_text))


def without_data(page_text: str) -> str:
    return DATA_LINE.sub("", page_text)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return copy_inputs(tmp_path / "copy")


@pytest.fixture(scope="session")
def page_text() -> str:
    return (build_data.ROOT / build_data.PAGE).read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def page_data(page_text: str) -> dict[str, Any]:
    return read_data(page_text)


@pytest.fixture
def run_main(root: Path, capsys: pytest.CaptureFixture[str]) -> Callable[[], tuple[int, str, str]]:
    def run() -> tuple[int, str, str]:
        code = build_data.main([], root=root)
        out = capsys.readouterr()
        return code, out.out, out.err

    return run
