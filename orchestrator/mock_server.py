"""Mock HTTP API with canned answers, for developing clients without a backend.

It serves the same models and status codes as the real server, with the same 413 body cap
and 422 bodies. The answer is picked by keyword in the question; mode "local" always
returns 503. Every answer carries a canned trace: the tools of its route ran, the others
were skipped, and the check and chart steps ran only for an answered question. POST /ask/stream
sends that trace step by step with a short pause per step, then the same answer, in the events
of the real server (mode "local" ends with the error event).

Run it:
    uv run uvicorn orchestrator.mock_server:app --host 127.0.0.1 --port 8000
"""

import asyncio
import time
from collections.abc import AsyncGenerator
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import TypeAdapter

from orchestrator.api_contract import (
    TRACE_ORDER,
    AskRequest,
    AskResponse,
    ErrorDetail,
    HealthComponents,
    HealthResponse,
    TraceStep,
)
from orchestrator.http_guards import ASK_PATH, ASK_STREAM_PATH, add_request_guards
from orchestrator.llm import LOCAL_NOT_CONFIGURED
from orchestrator.stream import EventStream, closing_frames, step_frame

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "mock_responses.json"
KEYWORDS = ("revenue", "late", "anomal")
NO_MATCH_KEY = "no_match"
REQUIRED_KEYS = frozenset((*KEYWORDS, NO_MATCH_KEY))
# The GitHub Pages finance Console asks the live system through a public tunnel.
ALLOWED_ORIGINS = ["http://localhost:5173", "http://localhost:8501", "https://afel6.github.io"]
MS_PER_SECOND = 1000
STATUS_LOCAL_UNAVAILABLE = 503
# Typical milliseconds per step of a live answer, shown in the canned traces.
CANNED_STEP_MS = {
    "plan": 900,
    "rag": 450,
    "sql": 40,
    "anomaly": 35,
    "kg": 120,
    "write": 1800,
    "check": 6,
    "chart": 1,
}
TOOL_STEPS = frozenset({"rag", "sql", "anomaly", "kg"})
STREAM_STEP_DELAY_S = 0.15  # pause between a step's start and end events on POST /ask/stream
AFTER_ANSWER_STEPS = frozenset({"check", "chart"})


def _load_responses() -> dict[str, AskResponse]:
    """Read and validate the canned responses; fail clearly on a missing key."""
    raw = FIXTURE_PATH.read_text(encoding="utf-8")
    responses = TypeAdapter(dict[str, AskResponse]).validate_json(raw)
    if set(responses) != REQUIRED_KEYS:
        raise RuntimeError(
            f"{FIXTURE_PATH.name} must have exactly these keys: {sorted(REQUIRED_KEYS)}; "
            f"found: {sorted(responses)}"
        )
    return responses


def _ran(step: str, reply: AskResponse) -> bool:
    if step in TOOL_STEPS:
        return step in reply.route
    return step not in AFTER_ANSWER_STEPS or reply.outcome == "answered"


def _canned_trace(reply: AskResponse) -> list[TraceStep]:
    """A trace in the fixed order: plan and write ran, the route's tools ran and the others were
    skipped, and check and chart ran only for an answered reply."""
    return [
        TraceStep(step=step, ms=CANNED_STEP_MS[step], status="ok")
        if _ran(step, reply)
        else TraceStep(step=step, ms=0, status="skipped")
        for step in TRACE_ORDER
    ]


RESPONSES = {
    key: reply.model_copy(update={"trace": _canned_trace(reply)})
    for key, reply in _load_responses().items()
}

app = FastAPI(title="SovereignFin-3M mock API", version="0.1.0")
add_request_guards(app)
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
    allow_credentials=False,
)


def _pick_key(question: str) -> str:
    """Return the first keyword found in the question, or the no-match key."""
    folded = question.casefold()
    return next((word for word in KEYWORDS if word in folded), NO_MATCH_KEY)


@app.post(ASK_PATH, response_model=AskResponse, responses={503: {"model": ErrorDetail}})
def ask(request: AskRequest) -> AskResponse:
    """Return the canned answer that matches the question."""
    start = time.perf_counter()
    if request.mode == "local":
        raise HTTPException(status_code=STATUS_LOCAL_UNAVAILABLE, detail=LOCAL_NOT_CONFIGURED)
    latency_ms = max(0, int((time.perf_counter() - start) * MS_PER_SECOND))
    return RESPONSES[_pick_key(request.question)].model_copy(
        update={"mode": request.mode, "latency_ms": latency_ms}
    )


@app.post(ASK_STREAM_PATH, response_class=EventStream, status_code=200)
async def ask_stream(request: AskRequest) -> EventStream:
    """Stream the canned answer's trace one step at a time, then the answer."""
    return EventStream(_canned_frames(request))


async def _canned_frames(request: AskRequest) -> AsyncGenerator[bytes]:
    start = time.perf_counter()
    if request.mode == "local":
        for frame in closing_frames(LOCAL_NOT_CONFIGURED, set()):
            yield frame
        return
    reply = RESPONSES[_pick_key(request.question)]
    ran = [item for item in reply.trace or [] if item.status != "skipped"]
    for item in ran:
        yield step_frame(item.step, None)
        await asyncio.sleep(STREAM_STEP_DELAY_S)
        yield step_frame(item.step, (item.ms, item.status))
    latency_ms = max(0, int((time.perf_counter() - start) * MS_PER_SECOND))
    answered = reply.model_copy(update={"mode": request.mode, "latency_ms": latency_ms})
    for frame in closing_frames(answered, {item.step for item in ran}):
        yield frame


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Report every component as up."""
    return HealthResponse(
        status="ok",
        components=HealthComponents(llm="up", qdrant="up", postgres="up"),
    )
