"""One conversation: its thread id and its turns, answered in the background.

Streamlit may stop a page run at any widget event and start a new one at once, while the old
run still waits for the API. Each question is therefore sent by a background thread, exactly
once, with the thread id it was asked under; its reply lands in the turn it belongs to, whichever
page run is showing the conversation by then.
"""

import itertools
import logging
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace

from frontend.fallback.client import ASK_TIMEOUT_S, Failure
from orchestrator.api_contract import AskResponse

logger = logging.getLogger(__name__)

UNEXPECTED_ERROR = "This page hit an error while answering. Try again."
# A page run waits a little longer than a request may take, so it shows the reply itself.
WAIT_MARGIN_S = 5.0
ANSWER_WAIT_S = ASK_TIMEOUT_S + WAIT_MARGIN_S

Fetch = Callable[[str], AskResponse | Failure]


def new_thread_id() -> str:
    """A fresh conversation id: 32 hex characters, within the API's thread_id rule."""
    return uuid.uuid4().hex


@dataclass(frozen=True)
class Turn:
    """One question and, once it is answered, its reply or one error line."""

    key: int
    question: str
    reply: AskResponse | None = None
    error: str | None = None

    @property
    def waiting(self) -> bool:
        return self.reply is None and self.error is None


class Conversation:
    """The turns of one browser session, shared by every page run of that session."""

    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._keys = itertools.count()
        self._thread_id = new_thread_id()
        self._turns: tuple[Turn, ...] = ()

    @property
    def thread_id(self) -> str:
        with self._changed:
            return self._thread_id

    @property
    def turns(self) -> tuple[Turn, ...]:
        with self._changed:
            return self._turns

    def ask(self, question: str, fetch: Fetch) -> None:
        """Add a waiting turn and answer it in the background under the current thread id."""
        with self._changed:
            turn = Turn(next(self._keys), question)
            thread_id = self._thread_id
            self._turns = (*self._turns, turn)
        worker = threading.Thread(
            target=self._answer, args=(turn.key, thread_id, fetch), daemon=True
        )
        worker.start()

    def restart(self) -> None:
        """Start a new conversation; replies still on their way for the old one are dropped."""
        with self._changed:
            self._thread_id = new_thread_id()
            self._turns = ()
            self._changed.notify_all()

    def wait_for_answers(self, timeout: float) -> bool:
        """Block until no turn is waiting or the timeout passes; True when none is waiting."""
        with self._changed:
            return self._changed.wait_for(self._nothing_waiting, timeout)

    def _nothing_waiting(self) -> bool:
        return not any(turn.waiting for turn in self._turns)

    def _answer(self, key: int, thread_id: str, fetch: Fetch) -> None:
        try:
            result = fetch(thread_id)
        except Exception:
            logger.exception("Answering a question failed")
            result = Failure(UNEXPECTED_ERROR)
        if isinstance(result, Failure):
            done = {"error": result.message}
        else:
            done = {"reply": result}
        with self._changed:
            if self._thread_id == thread_id:
                self._turns = tuple(
                    replace(turn, **done) if turn.key == key else turn for turn in self._turns
                )
            self._changed.notify_all()
