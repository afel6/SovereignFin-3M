"""Server-sent events for POST /ask/stream, shared by the API and the mock.

A trace step sends a "step" event when it starts, {"step", "status": "running"}, and when it ends,
{"step", "status", "ms"} with the trace's own entry; a step the run did not reach ends as
"skipped" (ms 0) just before the answer. Then exactly one final event: "answer" (the /ask body,
byte for byte) or "error" ({"detail": one line, as /ask words it}). Closing the stream, however
it ends, tells the run to stop before its next step or LLM request.

Imports only the standard library, FastAPI, Starlette and the API models, so the mock runs with
the api group.
"""

import asyncio
import json
import threading
from collections.abc import AsyncGenerator, Awaitable, Callable

from fastapi.sse import format_sse_event
from starlette.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

from orchestrator.api_contract import AskResponse, ErrorDetail, TraceStatus, TraceStepName

EVENT_STREAM = "text/event-stream"
# Sent as given: a media type set by Starlette would gain "; charset=utf-8".
STREAM_HEADERS = {
    "content-type": EVENT_STREAM,
    "cache-control": "no-store",
    "x-accel-buffering": "no",
}
STEP_EVENT = "step"
ANSWER_EVENT = "answer"
ERROR_EVENT = "error"
RUNNING = "running"
COMPACT = (",", ":")  # the separators of the /ask body

StepEnd = tuple[int, TraceStatus]  # (ms, status), as the trace records it
Outcome = AskResponse | str  # the reply, or the one-line error detail
_FINISHED = object()


def step_frame(step: TraceStepName, end: StepEnd | None) -> bytes:
    """The event for a step that starts (`end` None) or ends with `end`."""
    data = (
        {"step": step, "status": RUNNING}
        if end is None
        else {"step": step, "status": end[1], "ms": end[0]}
    )
    return format_sse_event(data_str=json.dumps(data, separators=COMPACT), event=STEP_EVENT)


def closing_frames(outcome: Outcome, ended: set[str]) -> list[bytes]:
    """The error event; or the end events of the trace steps not reported yet, then the answer."""
    if isinstance(outcome, str):
        detail = ErrorDetail(detail=outcome).model_dump_json()
        return [format_sse_event(data_str=detail, event=ERROR_EVENT)]
    unreported = [item for item in outcome.trace or [] if item.step not in ended]
    steps = [step_frame(item.step, (item.ms, item.status)) for item in unreported]
    return [*steps, format_sse_event(data_str=outcome.model_dump_json(), event=ANSWER_EVENT)]


class EventStream(StreamingResponse):
    """A text/event-stream reply with no caching and no proxy buffering; its frames are closed
    however the reply ends, so a client that leaves runs the frames' cleanup at once."""

    media_type = EVENT_STREAM

    def __init__(self, frames: AsyncGenerator[bytes]) -> None:
        super().__init__(frames, headers=STREAM_HEADERS)
        self._frames = frames

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            await self._frames.aclose()


class StepFeed:
    """Carries step reports from the graph's worker threads to the stream; setting `cancelled`
    stops the run before its next step or LLM request."""

    def __init__(self) -> None:
        self._loop = asyncio.get_running_loop()
        self.queue: asyncio.Queue = asyncio.Queue()
        self.cancelled = threading.Event()

    def on_step(self, step: TraceStepName, end: StepEnd | None) -> None:
        """Called on a worker thread as a step starts or ends; nothing is sent once cancelled."""
        if not self.cancelled.is_set():
            self._loop.call_soon_threadsafe(self.queue.put_nowait, (step, end))


def stream_run(run: Callable[[StepFeed], Awaitable[Outcome]]) -> EventStream:
    """Stream one run: `run(feed)` reports its steps to `feed` and returns its outcome."""
    return EventStream(_run_frames(run))


async def _run_frames(run: Callable[[StepFeed], Awaitable[Outcome]]) -> AsyncGenerator[bytes]:
    feed = StepFeed()
    task = asyncio.ensure_future(run(feed))
    # Queued after every step report: those were queued before the run's thread returned.
    task.add_done_callback(lambda _: feed.queue.put_nowait(_FINISHED))
    ended: set[str] = set()
    try:
        while (item := await feed.queue.get()) is not _FINISHED:
            step, end = item
            if end is not None:
                ended.add(step)
            yield step_frame(step, end)
        for frame in closing_frames(task.result(), ended):
            yield frame
    finally:
        feed.cancelled.set()
        task.cancel()
