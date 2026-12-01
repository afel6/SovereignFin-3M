"""Every input assumption names a source, and every repository reference resolves."""

import re
from pathlib import Path

import pytest

from docs.report.calc.files import load_json
from docs.report.calc.tests.conftest import INPUTS

ROOT = Path(__file__).resolve().parents[4]
CONTRACT_BLOCKS = set(
    re.findall(r"^```contract ([\w-]+)$", (ROOT / "docs/contracts.md").read_text("utf-8"), re.M)
)


def _assumptions(node, where=""):
    """Yield every dict that carries a "value" key, with its location."""
    if isinstance(node, dict):
        if "value" in node:
            yield where, node
        for key, child in node.items():
            yield from _assumptions(child, f"{where}.{key}")
    elif isinstance(node, list):
        for i, child in enumerate(node):
            yield from _assumptions(child, f"{where}[{i}]")


@pytest.mark.parametrize("name", ["cocomo.json", "value.json", "schedule.json", "sloc.json"])
def test_every_assumption_has_a_source_or_reason(name):
    data = load_json(INPUTS / name)
    for where, item in _assumptions(data):
        if where.endswith(".mode") or where.endswith(".effort_basis"):
            assert item.get("reason"), where
        else:
            assert item.get("source"), where


def _check_reference(ref):
    path, _, anchor = ref.partition("#")
    file_part, _, line = path.partition(":")
    target = ROOT / file_part
    assert target.exists(), ref
    if anchor:
        assert anchor in CONTRACT_BLOCKS, ref
    if line:
        assert 1 <= int(line) <= len(target.read_text("utf-8").splitlines()), ref


def test_every_counted_function_points_at_a_real_source():
    for item in load_json(INPUTS / "fpa.json")["items"]:
        assert item["from"], item["id"]
        for ref in item["from"]:
            _check_reference(ref)


def test_every_decision_table_citation_holds_its_code():
    for table in load_json(INPUTS / "decision_tables.json")["tables"]:
        for entry in [*table["conditions"], *table["rules"]]:
            for cite in entry["cite"]:
                path, _, line = cite["at"].partition(":")
                lines = (ROOT / path).read_text("utf-8").splitlines()
                assert cite["text"] in lines[int(line) - 1], cite["at"]


def test_every_matrix_option_has_reasons_and_pros_and_cons():
    data = load_json(INPUTS / "matrix.json")
    assert len(data["options"]) >= 4
    assert 5 <= len(data["criteria"]) <= 7
    for option in data["options"]:
        assert option["advantages"] and option["disadvantages"], option["id"]
        assert all(s["reason"] for s in option["scores"].values()), option["id"]


def test_every_gsc_and_driver_has_a_reason():
    assert all(g["reason"] for g in load_json(INPUTS / "fpa.json")["gsc"])
    assert all(d["reason"] for d in load_json(INPUTS / "cocomo.json")["drivers"])
