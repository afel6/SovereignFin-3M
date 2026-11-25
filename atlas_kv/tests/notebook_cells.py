"""Loads the AtlasKV Colab notebook and runs its top-level definitions for the tests."""

import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

NOTEBOOK = Path(__file__).resolve().parents[2] / "notebooks" / "atlaskv_colab.ipynb"


def src(cell):
    s = cell["source"]
    return s if isinstance(s, str) else "".join(s)


@lru_cache(maxsize=1)
def _trees():
    cells = json.loads(NOTEBOOK.read_text(encoding="utf-8"))["cells"]
    return [ast.parse(src(c)) for c in cells if c["cell_type"] == "code"]


def _node_name(node):
    if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
        return node.name
    if isinstance(node, ast.Assign) and len(node.targets) == 1:
        target = node.targets[0]
        return target.id if isinstance(target, ast.Name) else None
    return None


def load(*names, **given):
    """Exec the requested top-level defs and constants of the code cells; return the namespace."""
    nodes = [n for tree in _trees() for n in tree.body if _node_name(n) in names]
    missing = [n for n in names if n not in {_node_name(x) for x in nodes}]
    assert not missing, f"notebook has no top-level {missing}"
    module = ast.fix_missing_locations(ast.Module(body=nodes, type_ignores=[]))
    ns = dict(ast=ast, hashlib=hashlib, json=json, os=os, re=re, shutil=shutil)
    ns.update(subprocess=subprocess, sys=sys, Path=Path, **given)
    exec(compile(module, "notebook", "exec"), ns)
    return ns


def cell_with(code_cells, text):
    hits = [src(c) for c in code_cells if text in src(c)]
    assert hits, f"no code cell holds {text!r}"
    return hits[0]


def code_text():
    cells = json.loads(NOTEBOOK.read_text(encoding="utf-8"))["cells"]
    return "\n".join(src(c) for c in cells if c["cell_type"] == "code")
