"""Spacing of the vector store requests, for runs against a rate-limited store."""

import math
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from rag_engine import store

PACE_INVALID = "--pace must be a finite number, 0 or more."


def parse_pace(text: str) -> float:
    """Read a --pace value; ValueError(PACE_INVALID) unless it is a finite number, 0 or more."""
    try:
        value = float(text)
    except ValueError as exc:
        raise ValueError(PACE_INVALID) from exc
    if not math.isfinite(value) or value < 0:
        raise ValueError(PACE_INVALID)
    return value


@contextmanager
def paced(
    interval_s: float,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> Iterator[None]:
    """Start each store query at least interval_s after the previous one started."""
    original = store.run_query
    if interval_s <= 0:
        yield
        return
    lock = threading.Lock()
    last: list[float] = []

    def run_paced(call):
        with lock:
            if last:
                wait = last[0] + interval_s - clock()
                if wait > 0:
                    sleep(wait)
            last[:] = [clock()]
        return original(call)

    store.run_query = run_paced
    try:
        yield
    finally:
        store.run_query = original
