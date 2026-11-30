"""Shared builders for the core benchmark tests: run-log rows, /ask replies and reply lines."""

import json
from pathlib import Path

from evaluation.core import runner
from orchestrator.api_contract import TRACE_ORDER, AskResponse, TraceStep

LINE_KEYS = ["id", "arm", "started_at", "code_version", "error", "reply"]
STARTED_AT = "2026-11-26T10:15:00Z"
TRACE = tuple(TraceStep(step=step, ms=3, status="ok") for step in TRACE_ORDER)


def row(**over: str) -> dict[str, str]:
    """A run-log row with every column; the fields given replace the defaults."""
    base = dict.fromkeys(runner.RUN_COLUMNS, "")
    base.update(
        id="tenk-1",
        kind="tenk",
        arm="system",
        outcome="answered",
        latency_ms="1234",
        started_at=STARTED_AT,
        code_version="abc1234",
    )
    return {**base, **over}


def response(**fields: object) -> AskResponse:
    """An /ask reply without a trace; the fields given replace the defaults."""
    base = {
        "answer": "An answer.",
        "outcome": "answered",
        "citations": [],
        "chart": None,
        "route": ["rag"],
        "latency_ms": 0,
        "mode": "cloud",
        "warnings": [],
    }
    return AskResponse(**{**base, **fields})


def read_replies(path: Path) -> list[dict]:
    """The reply lines of a replies file; fails if the last line is not ended or one is blank."""
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8")
    assert text == "" or text.endswith("\n")
    lines = text.split("\n")[:-1]
    assert all(lines)
    return [json.loads(line) for line in lines]


def app_reads(reply: dict) -> bool:
    """Whether the app's answer shape check would take the reply: every AskResponse field in its
    JSON type, and a trace that is a list when the key is there (never null)."""
    AskResponse.model_validate_json(json.dumps(reply), strict=True)
    return "trace" not in reply or isinstance(reply["trace"], list)
