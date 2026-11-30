"""Spacing of store queries: fake clock and sleep, no real waiting."""

import threading

import pytest

from evaluation.retrieval.pacing import PACE_INVALID, paced, parse_pace
from rag_engine import store

INTERVAL = 10.0


class FakeTime:
    """A clock that moves only when asked, and a sleep that moves it.

    Each thread keeps its own last reading, which is the start the pacer recorded under its lock.
    """

    def __init__(self, now=100.0):
        self.now = now
        self.sleeps = []
        self.seen = threading.local()

    def clock(self):
        self.seen.last = self.now
        return self.now

    def last_reading(self):
        """This thread's last clock reading; the shared time when it never read the clock."""
        return getattr(self.seen, "last", self.now)

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


@pytest.fixture
def started(monkeypatch):
    """Replace the store query with one that records the clock at its start."""
    state = {"starts": [], "time": FakeTime(), "duration": 0.0}

    def fake_run_query(call):
        state["starts"].append(state["time"].last_reading())
        state["time"].now += state["duration"]
        return call()

    monkeypatch.setattr(store, "run_query", fake_run_query)
    state["original"] = fake_run_query
    return state


def test_second_call_waits_until_one_interval_after_the_first_started(started):
    """Catches no wait, a full interval after every call, or timing from the call's end."""
    time = started["time"]
    started["duration"] = 4.0
    with paced(INTERVAL, time.clock, time.sleep):
        store.run_query(lambda: None)
        store.run_query(lambda: None)
    assert time.sleeps == [6.0]
    assert started["starts"] == [100.0, 110.0]


def test_no_sleep_when_the_interval_has_already_passed(started):
    """Catches sleeping a fixed interval regardless of the time elapsed."""
    time = started["time"]
    with paced(INTERVAL, time.clock, time.sleep):
        store.run_query(lambda: None)
        time.now += 25.0
        store.run_query(lambda: None)
    assert time.sleeps == []


def test_the_first_call_never_waits_and_results_pass_through(started):
    """Catches a first-call wait and a wrapper that drops the call's result."""
    time = started["time"]
    with paced(INTERVAL, time.clock, time.sleep):
        assert store.run_query(lambda: "answer") == "answer"
    assert time.sleeps == []


@pytest.mark.parametrize("interval", [0, 0.0, -3.0])
def test_zero_or_negative_interval_never_sleeps(started, interval):
    """Catches sleeping for an interval of 0 or a negative wait."""
    time = started["time"]
    with paced(interval, time.clock, time.sleep):
        store.run_query(lambda: None)
        store.run_query(lambda: None)
    assert time.sleeps == []
    assert len(started["starts"]) == 2


def test_original_query_function_is_restored_after_exit(started):
    """Catches leaving the wrapper installed after the block."""
    time = started["time"]
    with paced(INTERVAL, time.clock, time.sleep):
        assert store.run_query is not started["original"]
    assert store.run_query is started["original"]


def test_original_is_restored_after_an_exception_and_the_error_propagates(started):
    """Catches a missing finally, or swallowing the error."""
    time = started["time"]
    with pytest.raises(RuntimeError, match="boom"), paced(INTERVAL, time.clock, time.sleep):
        raise RuntimeError("boom")
    assert store.run_query is started["original"]


def test_concurrent_calls_still_start_an_interval_apart(started):
    """Catches a wrapper without a lock, where two threads both read the same last start."""
    time = started["time"]
    count = 6
    with paced(INTERVAL, time.clock, time.sleep):
        workers = [
            threading.Thread(target=store.run_query, args=(lambda: None,)) for _ in range(count)
        ]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=60)
    starts = sorted(started["starts"])
    assert len(starts) == count
    assert [b - a for a, b in zip(starts, starts[1:], strict=False)] == [INTERVAL] * (count - 1)


@pytest.mark.parametrize(("text", "value"), [("0", 0.0), ("2.5", 2.5), ("0.0", 0.0)])
def test_parse_pace_accepts_zero_and_positive_finite_numbers(text, value):
    """Catches refusing 0 (the default) or a fractional pace."""
    assert parse_pace(text) == value


@pytest.mark.parametrize("text", ["-1", "-0.001", "nan", "inf", "-inf", "abc", ""])
def test_parse_pace_refuses_negative_non_finite_and_non_numbers_with_one_line(text):
    """Catches accepting nan or inf (they compare false to < 0), or a raw float() error."""
    with pytest.raises(ValueError) as caught:
        parse_pace(text)
    assert str(caught.value) == PACE_INVALID == "--pace must be a finite number, 0 or more."
