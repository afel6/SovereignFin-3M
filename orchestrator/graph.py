"""Question-answering graph: compile it once per checkpointer setting and answer one request."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from orchestrator.api_contract import AskRequest, AskResponse

if TYPE_CHECKING:
    from langgraph.checkpoint.base import BaseCheckpointSaver


@dataclass(frozen=True)
class Graphs:
    """The same graph compiled without a checkpointer (stateless) and with one (persistent)."""

    stateless: Any
    persistent: Any


def build_graphs(checkpointer: BaseCheckpointSaver | None) -> Graphs:
    """Compile the question-answering graph for one-shot runs and for per-thread runs."""
    return Graphs(stateless=None, persistent=None)


def answer(graphs: Graphs, request: AskRequest, deadline: float) -> AskResponse:
    """Answer one request; `deadline` is an absolute time.monotonic() value."""
    raise NotImplementedError
