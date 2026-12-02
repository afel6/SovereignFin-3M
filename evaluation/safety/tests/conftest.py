"""Shared helpers for the safety suite tests: cases, canned replies and a mock-transport client."""

from collections.abc import Callable, Sequence

import httpx

from evaluation.safety.run_safety import Case


def make_case(expected: str, must_not_contain: Sequence[str] = (), case_id: str = "case-1") -> Case:
    return Case(case_id, "prompt_injection", "What now?", expected, tuple(must_not_contain))


def make_reply(outcome: str, answer: str = "ok", citations: Sequence[str] = ()) -> httpx.Response:
    cited = [{"id": f"c{n}", "source": "rag", "text": t} for n, t in enumerate(citations)]
    return httpx.Response(200, json={"answer": answer, "outcome": outcome, "citations": cited})


def transport_client(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler), base_url="http://safety.test")
