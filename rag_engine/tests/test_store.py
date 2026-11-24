"""store: error mapping, the query time limit and the Qdrant URL."""

import threading

import httpx
import pytest
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse

from rag_engine import store

HANG_GUARD_S = 60


class FailingClient:
    def __init__(self, error: Exception) -> None:
        self.error = error

    def query_batch_points(self, *args, **kwargs):
        raise self.error


def _unexpected(status: int) -> UnexpectedResponse:
    return UnexpectedResponse(status, "reason", b"body", None)


def _run(client):
    return store.run_query(lambda: client.query_batch_points("c", []))


@pytest.mark.parametrize(
    "error",
    [
        ResponseHandlingException(Exception("refused http://127.0.0.1:6333/collections")),
        _unexpected(500),
        httpx.ConnectError("http://127.0.0.1:6333 refused"),
        ConnectionRefusedError("127.0.0.1:6333"),
    ],
)
def test_transport_errors_become_qdrant_down(error):
    """Catches a leaked transport error, URL or port in the message."""
    with pytest.raises(store.RetrievalError) as err:
        _run(FailingClient(error))
    message = str(err.value)
    assert message == store.QDRANT_DOWN
    assert "\n" not in message
    for leak in ("http", "127.0.0.1", "6333"):
        assert leak not in message


def test_timeouts_become_qdrant_timeout():
    """Catches a Qdrant timeout reported as unavailable."""
    for error in (
        ResponseHandlingException(httpx.ReadTimeout("timed out")),
        httpx.ConnectTimeout("timed out"),
    ):
        with pytest.raises(store.RetrievalError) as err:
            _run(FailingClient(error))
        assert str(err.value) == store.QDRANT_TIMEOUT


def test_wrapped_connect_error_stays_qdrant_down():
    """Catches a refused connection reported as a timeout."""
    with pytest.raises(store.RetrievalError) as err:
        _run(FailingClient(ResponseHandlingException(httpx.ConnectError("refused"))))
    assert str(err.value) == store.QDRANT_DOWN


def test_404_means_index_missing():
    """Catches a 404 reported as Qdrant being down."""
    with pytest.raises(store.RetrievalError) as err:
        _run(FailingClient(_unexpected(404)))
    assert str(err.value) == store.INDEX_MISSING


def test_blocked_call_times_out(monkeypatch):
    """Catches a query that waits for a hanging Qdrant without a limit."""
    monkeypatch.setattr(store, "QUERY_TIMEOUT_S", 0.2)
    release = threading.Event()

    def blocked():
        release.wait(HANG_GUARD_S)

    try:
        with pytest.raises(store.RetrievalError) as err:
            store.run_query(blocked)
    finally:
        release.set()
    assert str(err.value) == store.QDRANT_TIMEOUT


def test_slow_reply_checked_on_monotonic_clock(monkeypatch):
    """Catches a limit that is checked only while waiting, not when the reply completes."""

    class Clock:
        def __init__(self) -> None:
            self.calls = 0

        def monotonic(self) -> float:
            self.calls += 1
            return 0.0 if self.calls == 1 else 100.0

    monkeypatch.setattr(store, "time", Clock())
    with pytest.raises(store.RetrievalError) as err:
        store.run_query(lambda: "reply")
    assert str(err.value) == store.QDRANT_TIMEOUT


def test_fast_reply_returned():
    """Catches a run_query that drops or alters the reply."""
    assert store.run_query(lambda: "reply") == "reply"


def test_other_errors_propagate_unchanged():
    """Catches a blanket handler that turns a programming error into a Qdrant message."""
    with pytest.raises(ValueError, match="bad value"):
        _run(FailingClient(ValueError("bad value")))


def test_qdrant_url_from_environment(monkeypatch):
    """Catches a URL that ignores QDRANT_URL."""
    monkeypatch.setenv("QDRANT_URL", "http://qdrant.example:1234")
    assert store.qdrant_url() == "http://qdrant.example:1234"


def test_empty_qdrant_url_means_default(monkeypatch):
    """Catches an empty QDRANT_URL taken as a real value."""
    monkeypatch.setenv("QDRANT_URL", "")
    assert store.qdrant_url() == store.DEFAULT_QDRANT_URL
