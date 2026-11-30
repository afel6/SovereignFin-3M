"""Unit tests of Conversation: background answers, restarts, ordering and waiting."""

import logging
import threading
from collections.abc import Callable
from time import monotonic

import pytest

from frontend.fallback import conversation
from frontend.fallback.client import Failure
from frontend.fallback.conversation import Conversation
from frontend.fallback.tests.conftest import THREAD_ID_PATTERN, ask_reply
from orchestrator.api_contract import AskResponse

HANG_GUARD_S = 60
CHANGE_POLL_S = 0.05


def reply(answer: str = "An answer.") -> AskResponse:
    return AskResponse.model_validate(ask_reply(answer=answer))


class Gated:
    """A fetch stand-in that records its thread ids and returns once released."""

    def __init__(self, result: AskResponse | Failure) -> None:
        self.result = result
        self.release = threading.Event()
        self.thread_ids: list[str] = []

    def __call__(self, thread_id: str) -> AskResponse | Failure:
        self.thread_ids.append(thread_id)
        self.release.wait(HANG_GUARD_S)
        return self.result


def wait_until_answered(talk: Conversation, index: int) -> None:
    """Wait on the conversation's changes until turn `index` is answered (or the guard passes)."""
    deadline = monotonic() + HANG_GUARD_S
    while talk.turns[index].waiting and monotonic() < deadline:
        talk.wait_for_answers(CHANGE_POLL_S)


def test_ask_adds_a_waiting_turn_and_fetches_once_with_the_current_thread_id():
    """Catches a turn added late, a second fetch, or a thread id read after the ask."""
    talk = Conversation()
    fetch = Gated(reply())
    asked_under = talk.thread_id
    talk.ask("Sales?", fetch)
    (turn,) = talk.turns
    assert turn.question == "Sales?"
    assert turn.waiting
    fetch.release.set()
    assert talk.wait_for_answers(HANG_GUARD_S)
    assert talk.turns[0].reply == reply()
    assert not talk.turns[0].waiting
    assert fetch.thread_ids == [asked_under]


def test_failure_result_becomes_the_turn_error():
    talk = Conversation()
    fetch = Gated(Failure("Cannot reach it."))
    fetch.release.set()
    talk.ask("q", fetch)
    assert talk.wait_for_answers(HANG_GUARD_S)
    assert talk.turns[0].error == "Cannot reach it."
    assert talk.turns[0].reply is None


def test_unexpected_exception_becomes_the_generic_error_and_is_logged(
    caplog: pytest.LogCaptureFixture,
):
    """Catches a turn that waits forever when the fetch raises."""

    def broken(_thread_id: str) -> AskResponse:
        raise RuntimeError("boom")

    talk = Conversation()
    with caplog.at_level(logging.ERROR):
        talk.ask("q", broken)
        assert talk.wait_for_answers(HANG_GUARD_S)
    assert talk.turns[0].error == conversation.UNEXPECTED_ERROR
    assert any(r.levelno == logging.ERROR for r in caplog.records)


def test_restart_drops_the_reply_still_on_its_way():
    """Catches a late reply landing in the new conversation."""
    talk = Conversation()
    fetch = Gated(reply())
    talk.ask("q", fetch)
    before = talk.thread_id
    talk.restart()
    assert talk.turns == ()
    assert talk.thread_id != before
    fetch.release.set()
    assert talk.wait_for_answers(HANG_GUARD_S)
    assert talk.turns == ()


def test_turns_keep_ask_order_when_answers_arrive_in_the_opposite_order():
    talk = Conversation()
    first, second = Gated(reply("First.")), Gated(reply("Second."))
    talk.ask("one", first)
    talk.ask("two", second)
    second.release.set()
    wait_until_answered(talk, 1)
    assert talk.turns[0].waiting
    first.release.set()
    assert talk.wait_for_answers(HANG_GUARD_S)
    assert [t.question for t in talk.turns] == ["one", "two"]
    assert [t.reply.answer for t in talk.turns] == ["First.", "Second."]


def test_wait_for_answers_is_false_while_a_turn_waits():
    talk = Conversation()
    fetch = Gated(reply())
    talk.ask("q", fetch)
    assert talk.wait_for_answers(0.01) is False
    fetch.release.set()
    assert talk.wait_for_answers(HANG_GUARD_S)


def test_new_thread_id_fits_the_api_rule_and_differs_each_time():
    make: Callable[[], str] = conversation.new_thread_id
    first, second = make(), make()
    assert THREAD_ID_PATTERN.match(first)
    assert first != second
