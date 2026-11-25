"""store: error mapping, the query time limit and the Qdrant URL."""

import contextlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse

from rag_engine import store

HANG_GUARD_S = 60
TRICKLE_GAP_S = 0.05
SHORT_LIMIT_S = 0.5
STUCK_CALLS = 4
TRICKLE_LENGTH = 1_000_000
HEALTHY_BODY = b'{"result": [], "status": "ok", "time": 0.0}'


class FailingClient:
    def __init__(self, error: Exception) -> None:
        self.error = error

    def query_batch_points(self, *args, **kwargs):
        raise self.error


def _unexpected(status: int) -> UnexpectedResponse:
    return UnexpectedResponse(status, "reason", b"body", None)


def _run(client):
    return store.run_query(lambda: client.query_batch_points("c", []))


class _QuietHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.answer()

    def answer(self):
        raise NotImplementedError


def _fixed_handler(body: bytes, content_type: str):
    class Fixed(_QuietHandler):
        def answer(self):
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return Fixed


def _trickle_handler(stop: threading.Event, hung_up: threading.Semaphore, part: str):
    """Answer one byte every TRICKLE_GAP_S, in the headers or in the body, until hung up."""

    class Trickle(_QuietHandler):
        def answer(self):
            if part == "headers":
                self.wfile.write(b"HTTP/1.1 200 OK\r\nX-Pad: ")
            else:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(TRICKLE_LENGTH))
                self.end_headers()
            self.wfile.flush()
            while not stop.is_set():
                try:
                    self.wfile.write(b" ")
                    self.wfile.flush()
                except OSError:
                    hung_up.release()
                    return
                stop.wait(TRICKLE_GAP_S)

    return Trickle


@contextlib.contextmanager
def _serving(handler, stop: threading.Event | None = None):
    """Serve the handler on a free loopback port; yield the base URL."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        if stop is not None:
            stop.set()
        server.shutdown()
        server.server_close()
        thread.join(HANG_GUARD_S)


@pytest.mark.parametrize(
    ("body", "content_type"),
    [
        (b"<html><body>sign in</body></html>", "text/html"),
        (b"\xff\x80 not utf-8", "application/json"),
    ],
)
def test_unparseable_ok_reply_becomes_qdrant_down(monkeypatch, body, content_type):
    """Catches a 200 reply that is not JSON leaking a decode error instead of QDRANT_DOWN."""
    with _serving(_fixed_handler(body, content_type)) as url:
        monkeypatch.setenv("QDRANT_URL", url)
        store.get_client.cache_clear()
        try:
            with pytest.raises(store.RetrievalError) as err:
                _run(store.get_client())
        finally:
            store.get_client.cache_clear()
    assert str(err.value) == store.QDRANT_DOWN


@pytest.mark.parametrize("part", ["headers", "body"])
def test_timed_out_calls_end_their_requests(monkeypatch, part):
    """Catches a time limit that leaves a request running while bytes keep arriving."""
    stop = threading.Event()
    hung_up = threading.Semaphore(0)
    original_limit = store.QUERY_TIMEOUT_S
    try:
        with (
            _serving(_trickle_handler(stop, hung_up, part), stop) as slow_url,
            _serving(_fixed_handler(HEALTHY_BODY, "application/json")) as healthy_url,
        ):
            monkeypatch.setattr(store, "QUERY_TIMEOUT_S", SHORT_LIMIT_S)
            monkeypatch.setenv("QDRANT_URL", slow_url)
            store.get_client.cache_clear()
            stuck_client = store.get_client()
            for _ in range(STUCK_CALLS):
                with pytest.raises(store.RetrievalError) as err:
                    _run(stuck_client)
                assert str(err.value) == store.QDRANT_TIMEOUT
            monkeypatch.setattr(store, "QUERY_TIMEOUT_S", original_limit)
            monkeypatch.setenv("QDRANT_URL", healthy_url)
            store.get_client.cache_clear()
            assert _run(store.get_client()) == []
            for _ in range(STUCK_CALLS):
                assert hung_up.acquire(timeout=HANG_GUARD_S)
    finally:
        store.get_client.cache_clear()


@pytest.mark.parametrize(
    "error",
    [
        ResponseHandlingException(Exception("refused http://127.0.0.1:6333/collections")),
        _unexpected(500),
        httpx.ConnectError("http://127.0.0.1:6333 refused"),
        ConnectionRefusedError("127.0.0.1:6333"),
        json.JSONDecodeError("Expecting value", "<html>", 0),
        UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte"),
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
