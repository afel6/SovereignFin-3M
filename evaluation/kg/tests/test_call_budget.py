"""harness.call_budget and harness.run_live: call counting, pacing and the live loop."""

import pytest

import orchestrator.llm as llm
from evaluation.kg import harness
from evaluation.kg.tests.kg_fakes import question


def test_call_budget_counts_calls_and_refuses_once_spent(monkeypatch) -> None:
    """Fails if calls are not counted, a call goes through at the limit, or the kind is not http."""
    seen = []
    monkeypatch.setattr(llm, "_exchange", lambda *args: seen.append(args) or (200, b"{}"))
    fake = llm._exchange
    with harness.call_budget(2) as budget:
        llm._exchange(None, None, b"1")
        llm._exchange(None, None, b"2")
        assert budget.used == 2
        with pytest.raises(llm.LLMError) as caught:
            llm._exchange(None, None, b"3")
    assert caught.value.kind == "http"
    assert str(caught.value) == harness.BUDGET_SPENT
    assert len(seen) == 2
    assert llm._exchange is fake


def _outcome(q, config) -> harness.Outcome:
    return harness.Outcome(q.id, q.relation, config, "answered", ("rag",), False, False, None)


def _live(monkeypatch, items, max_calls, calls_per_ask=2, on_outcome=None):
    events: list[str] = []
    monkeypatch.setattr(llm, "_exchange", lambda *args: (200, b"{}"))

    def fake_ask(graphs, q, config, before=None):
        events.append(f"{q.id}/{config}")
        for _ in range(calls_per_ask):
            llm._exchange(None, None, b"")
        return _outcome(q, config)

    monkeypatch.setattr(harness, "ask", fake_ask)
    sleeps: list[float] = []

    def fake_sleep(seconds):
        events.append("sleep")
        sleeps.append(seconds)

    outcomes, used = harness.run_live(
        None,
        items,
        1.5,
        max_calls,
        sleep=fake_sleep,
        clock=lambda: 0.0,
        on_outcome=on_outcome,
    )
    return outcomes, used, events, sleeps


def test_run_live_asks_both_configs_in_order_and_paces_only_inside_attempts(monkeypatch) -> None:
    """Fails if kg_on does not come before kg_off, or a sleep is added between asks."""
    items = [question(qid="a"), question(qid="b")]
    outcomes, used, events, sleeps = _live(monkeypatch, items, 100)
    assert [(o.question_id, o.config) for o in outcomes] == [
        ("a", "kg_on"),
        ("a", "kg_off"),
        ("b", "kg_on"),
        ("b", "kg_off"),
    ]
    assert used == 8
    assert events[:3] == ["a/kg_on", "sleep", "a/kg_off"]
    assert sleeps == [1.5] * (used - 1)


def test_run_live_calls_on_outcome_once_per_ask_in_order(monkeypatch) -> None:
    """Fails if on_outcome is skipped, called twice per ask, or out of order."""
    seen: list[harness.Outcome] = []
    outcomes, _, _, _ = _live(
        monkeypatch, [question(qid="a"), question(qid="b")], 100, on_outcome=seen.append
    )
    assert seen == outcomes
    assert len(seen) == 4


@pytest.mark.parametrize(("max_calls", "asked"), [(8, 4), (7, 2), (4, 2), (3, 0)])
def test_run_live_stops_before_a_question_when_fewer_than_four_calls_remain(
    monkeypatch, max_calls, asked
) -> None:
    """Fails if a question starts with fewer than 4 calls left, or one is skipped with 4 left."""
    items = [question(qid="a"), question(qid="b"), question(qid="c")]
    outcomes, used, _, _ = _live(monkeypatch, items, max_calls)
    assert len(outcomes) == asked
    assert used == asked * 2


class FakeClock:
    """A clock the test moves by hand; the fake exchange moves it while an attempt runs."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)


def _budget_attempt(monkeypatch, fake, lasts, fail=False):
    def exchange(*args):
        fake.now += lasts
        if fail:
            raise llm.LLMError("http", "boom")
        return (200, b"{}")

    monkeypatch.setattr(llm, "_exchange", exchange)


@pytest.mark.parametrize(("gap", "expected"), [(1.0, [2.0]), (3.0, []), (5.0, [])])
def test_call_budget_paces_from_the_end_of_the_previous_attempt(monkeypatch, gap, expected) -> None:
    """Fails if pacing runs start to start, sleeps before the first attempt, or sleeps when due."""
    fake = FakeClock()
    _budget_attempt(monkeypatch, fake, lasts=10.0)
    with harness.call_budget(5, 3.0, sleep=fake.sleep, clock=fake.clock):
        llm._exchange(None, None, b"")
        assert fake.sleeps == []
        fake.now += gap
        llm._exchange(None, None, b"")
    assert fake.sleeps == expected


def test_call_budget_paces_from_the_end_of_an_attempt_that_raised(monkeypatch) -> None:
    """Fails if a raising attempt does not set the end time the next attempt is paced from."""
    fake = FakeClock()
    _budget_attempt(monkeypatch, fake, lasts=10.0, fail=True)
    with harness.call_budget(5, 3.0, sleep=fake.sleep, clock=fake.clock):
        with pytest.raises(llm.LLMError):
            llm._exchange(None, None, b"")
        fake.now += 1.0
        with pytest.raises(llm.LLMError):
            llm._exchange(None, None, b"")
    assert fake.sleeps == [2.0]
