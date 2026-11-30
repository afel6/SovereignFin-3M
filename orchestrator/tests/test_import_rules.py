"""Import rules: leaf modules stay light, engine folders reach orchestrator only via two modules,
and a start the launcher refuses loads neither the app nor the vector store."""

import ast
import json
import os
import re
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from orchestrator.tests.backend_fakes import SERVER_ENV_VARS

ROOT = Path(__file__).resolve().parents[2]
LEAF_ALLOWED = set(sys.stdlib_module_names) | {"pydantic", "httpx", "__future__"}
SUBPROCESS_LIMIT_S = 120
SHARED = {"llm", "api_contract"}
ENGINE_FOLDERS = ["rag_engine", "rdl_engine", "atlas_kv"]
LAUNCHER_HEAVY = (
    "onnxruntime",
    "fastembed",
    "qdrant_client",
    "orchestrator.app",
    "orchestrator.graph",
)


def leaf_violations(source: str) -> list[str]:
    """Return imports of a leaf module that are not stdlib, pydantic or httpx, or are relative."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [a.name for a in node.names if a.name.split(".")[0] not in LEAF_ALLOWED]
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                found.append("." * node.level + (node.module or ""))
            elif node.module.split(".")[0] not in LEAF_ALLOWED:
                found.append(node.module)
    return found


def engine_violations(source: str) -> list[str]:
    """Return imports that reach orchestrator other than orchestrator.llm and api_contract."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                if parts[0] == "orchestrator" and (len(parts) == 1 or parts[1] not in SHARED):
                    found.append(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            parts = node.module.split(".")
            if parts[0] != "orchestrator":
                continue
            if len(parts) == 1:
                found += [f"orchestrator.{a.name}" for a in node.names if a.name not in SHARED]
            elif parts[1] not in SHARED:
                found.append(node.module)
    return found


@pytest.mark.parametrize("name", ["llm.py", "api_contract.py"])
def test_leaf_modules_import_only_light_packages(name):
    """Fails if llm.py or api_contract.py imports a heavy, third-party or relative module."""
    source = (ROOT / "orchestrator" / name).read_text(encoding="utf-8")
    assert leaf_violations(source) == []


def test_engine_folders_do_not_import_other_orchestrator_modules():
    """Fails if any file in an engine folder imports orchestrator beyond llm/api_contract."""
    report = []
    for folder in ENGINE_FOLDERS:
        for path in sorted((ROOT / folder).rglob("*.py")):
            source = path.read_text(encoding="utf-8")
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    line = ast.unparse(node)
                    if engine_violations(line):
                        report.append(f"{path.relative_to(ROOT)}:{node.lineno}: {line}")
    assert report == []


@pytest.mark.parametrize(
    "source",
    [
        "import orchestrator",
        "import orchestrator as o",
        "import orchestrator.app",
        "from orchestrator import mock_server",
        "from orchestrator import llm, app",
        "from orchestrator.mock_server import app",
        "def f():\n    import orchestrator.app",
    ],
)
def test_engine_checker_flags(source):
    """Fails if the engine checker misses a forbidden import form."""
    assert engine_violations(source)


@pytest.mark.parametrize(
    "source",
    [
        "import orchestrator.llm",
        "from orchestrator import llm, api_contract",
        "from orchestrator.llm import complete_text",
        "from orchestrator.api_contract import ChartSpec",
        "import orchestrator_tools",
    ],
)
def test_engine_checker_allows(source):
    """Fails if the engine checker flags an allowed import or a differently named package."""
    assert engine_violations(source) == []


@pytest.mark.parametrize(
    "source",
    [
        "import fastapi",
        "from orchestrator import api_contract",
        "from . import x",
        "def f():\n    import numpy",
    ],
)
def test_leaf_checker_flags(source):
    """Fails if the leaf checker misses a forbidden import form."""
    assert leaf_violations(source)


@pytest.mark.parametrize(
    "source",
    [
        "import json",
        "from typing import Literal",
        "import httpx",
        "from pydantic import BaseModel",
        "from __future__ import annotations",
    ],
)
def test_leaf_checker_allows(source):
    """Fails if the leaf checker flags an allowed import."""
    assert leaf_violations(source) == []


def test_mock_server_import_pulls_in_no_real_app_or_engine():
    """Fails if the mock pulls in the real app, LangGraph, a database driver or an engine."""
    heavy = (
        "langgraph, psycopg, rag_engine, rdl_engine, atlas_kv, database, qdrant_client, "
        "fastembed, torch"
    )
    code = (
        "import json, sys\n"
        f"HEAVY = {{n.strip() for n in {heavy!r}.split(',')}}\n"
        "import orchestrator.mock_server\n"
        "print(json.dumps(sorted(n for n in sys.modules"
        " if n.split('.')[0] in HEAVY or n == 'orchestrator.app')))\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        timeout=SUBPROCESS_LIMIT_S,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr[-500:]
    assert json.loads(done.stdout.strip().splitlines()[-1]) == []


def run_launcher(port: int, env: dict[str, str], checkpoint: Path) -> subprocess.CompletedProcess:
    """Run the launcher's main([]) on `port` with `checkpoint` as the checkpoint file, in a fresh
    interpreter; the last stdout line lists the LAUNCHER_HEAVY modules loaded by then."""
    lines = [
        "import json, sys",
        "from pathlib import Path",
        "from orchestrator import __main__ as entry, startup",
        f"entry.PORT = {port}",
        f"startup.CHECKPOINT_PATH = Path({str(checkpoint)!r})",
        "status = entry.main([])",
        f"print(json.dumps([n for n in {LAUNCHER_HEAVY!r} if n in sys.modules]))",
        "sys.exit(status)",
    ]
    return subprocess.run(
        [sys.executable, "-c", "\n".join(lines)],
        cwd=ROOT,
        env=env,
        timeout=SUBPROCESS_LIMIT_S,
        capture_output=True,
        text=True,
    )


@pytest.mark.parametrize(
    ("name", "value", "checkpoint", "pattern"),
    [
        (
            "DATABASE_URL",
            "postgresql://u@db.example:5432/x",
            "c.sqlite",
            r"DATABASE_URL must point to 127\.0\.0\.1\n",
        ),
        (
            "QDRANT_URL",
            "http://qdrant.example:6333",
            "c.sqlite",
            r"QDRANT_URL must point to 127\.0\.0\.1\n",
        ),
        (None, None, "c.sqlite", r"Port {port} on 127\.0\.0\.1 is already in use\.\n"),
        (
            None,
            None,
            "blocker/sub/c.sqlite",
            r"The checkpoint folder data/checkpoints cannot be created \(\w+\)\.\n",
        ),
    ],
    ids=["foreign-database", "foreign-qdrant", "busy-port", "checkpoint-folder"],
)
def test_refused_launch_loads_no_app_or_vector_store(
    name: str | None, value: str | None, checkpoint: str, pattern: str, tmp_path: Path
) -> None:
    """Fails a launcher that loads the app, the graph or the vector store (whose native libraries
    can print as they load) before its checks pass, so a refused start is not one stderr line,
    or that leaves the checkpoint probe to the app. `checkpoint` is under tmp_path, where
    "blocker" is a plain file, so no row writes into the checkout."""
    env = {key: val for key, val in os.environ.items() if key not in SERVER_ENV_VARS}
    if name is not None:
        env[name] = value
    (tmp_path / "blocker").write_text("x", encoding="utf-8")
    with socket.create_server(("127.0.0.1", 0)) as holder:
        port = holder.getsockname()[1]
        done = run_launcher(port, env, tmp_path / checkpoint)
    assert done.returncode == 1, done.stderr[-500:]
    assert json.loads(done.stdout.strip().splitlines()[-1]) == [], done.stderr[-500:]
    assert re.fullmatch(pattern.format(port=port), done.stderr), done.stderr[-500:]
