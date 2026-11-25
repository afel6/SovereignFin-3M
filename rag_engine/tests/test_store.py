"""store: error mapping, the query time limit and the Qdrant URL."""

import contextlib
import json
import socket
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
PROXY_NAMES = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "no_proxy",
)
PROXY_VARIABLES = tuple(name for name in PROXY_NAMES if name.upper() != "NO_PROXY")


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


def _trickle_handler(
    healthy: threading.Event,
    hung_up: threading.Semaphore,
    arrived: threading.Semaphore,
    part: str,
):
    """Trickle a byte every TRICKLE_GAP_S, in headers or body, until hung up or healthy."""

    class Trickle(_QuietHandler):
        def answer(self):
            arrived.release()
            if healthy.is_set():
                _fixed_handler(HEALTHY_BODY, "application/json").answer(self)
                return
            if part == "headers":
                self.wfile.write(b"HTTP/1.1 200 OK\r\nX-Pad: ")
            else:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(TRICKLE_LENGTH))
                self.end_headers()
            self.wfile.flush()
            while not healthy.is_set():
                try:
                    self.wfile.write(b" ")
                    self.wfile.flush()
                except OSError:
                    hung_up.release()
                    return
                healthy.wait(TRICKLE_GAP_S)

    return Trickle


def _counting_handler(seen: list):
    """Record the address of every connection and let the server close it."""

    class Counting(BaseHTTPRequestHandler):
        def handle(self):
            seen.append(self.client_address)

    return Counting


@pytest.fixture
def no_proxy_settings(monkeypatch):
    """Remove every proxy variable (both cases, NO_PROXY included) before a test sets one."""
    for name in PROXY_NAMES:
        monkeypatch.delenv(name, raising=False)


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
def test_unparseable_ok_reply_becomes_qdrant_down(use_qdrant_url, body, content_type):
    """Catches a 200 reply that is not JSON leaking a decode error instead of QDRANT_DOWN."""
    with _serving(_fixed_handler(body, content_type)) as url:
        use_qdrant_url(url)
        with pytest.raises(store.RetrievalError) as err:
            _run(store.get_client())
    assert str(err.value) == store.QDRANT_DOWN


@pytest.mark.parametrize("part", ["headers", "body"])
def test_timed_out_calls_end_their_requests(monkeypatch, use_qdrant_url, part):
    """Catches a time limit that leaves a request running while bytes keep arriving."""
    healthy = threading.Event()
    hung_up = threading.Semaphore(0)
    arrived = threading.Semaphore(0)
    with _serving(_trickle_handler(healthy, hung_up, arrived, part), healthy) as url:
        use_qdrant_url(url)
        client = store.get_client()
        with monkeypatch.context() as limit:
            limit.setattr(store, "QUERY_TIMEOUT_S", SHORT_LIMIT_S)
            for _ in range(STUCK_CALLS):
                with pytest.raises(store.RetrievalError) as err:
                    _run(client)
                assert str(err.value) == store.QDRANT_TIMEOUT
        assert arrived.acquire(timeout=HANG_GUARD_S)
        count = 1
        while arrived.acquire(blocking=False):
            count += 1
        for _ in range(count):
            assert hung_up.acquire(timeout=HANG_GUARD_S)
        healthy.set()
        assert store.get_client() is client
        assert _run(client) == []


class _SocketStream:
    def __init__(self, sock: socket.socket) -> None:
        self.sock = sock

    def get_extra_info(self, name: str) -> socket.socket:
        assert name == "socket"
        return self.sock


@pytest.mark.parametrize("event", store.SOCKET_EVENTS)
@pytest.mark.parametrize("end_first", [True, False], ids=["end-before-trace", "trace-before-end"])
def test_call_shuts_sockets_in_either_order(event: str, end_first: bool):
    """Catches a call that leaves a socket open when it ends before or after the socket arrives."""
    a, b = socket.socketpair()
    with a, b:
        call = store._Call()
        if end_first:
            call.end()
            call.trace(event, {"return_value": _SocketStream(a)})
        else:
            call.trace(event, {"return_value": _SocketStream(a)})
            call.end()
        b.settimeout(HANG_GUARD_S)
        assert b.recv(1) == b""


def _query_with(client_name: str) -> list:
    client = getattr(store, client_name)()
    with contextlib.closing(client):
        return _run(client)


@pytest.mark.parametrize("client_name", ["get_client", "build_client"])
@pytest.mark.parametrize("variable", ["HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"])
def test_qdrant_calls_skip_proxy_settings(
    monkeypatch, no_proxy_settings, use_qdrant_url, variable, client_name
):
    """Catches a Qdrant client that sends its request to the proxy named in the environment."""
    seen: list = []
    with (
        _serving(_counting_handler(seen)) as proxy_url,
        _serving(_fixed_handler(HEALTHY_BODY, "application/json")) as url,
    ):
        monkeypatch.setenv(variable, proxy_url)
        use_qdrant_url(url)
        assert _query_with(client_name) == []
    assert seen == []


@pytest.mark.parametrize("variable", ["HTTPS_PROXY", "https_proxy"])
def test_https_qdrant_calls_skip_proxy_settings(
    monkeypatch, no_proxy_settings, use_qdrant_url, variable
):
    """Catches an https Qdrant client that tunnels through the proxy named in the environment."""
    proxy_seen: list = []
    target_seen: list = []
    with (
        _serving(_counting_handler(proxy_seen)) as proxy_url,
        _serving(_counting_handler(target_seen)) as target_url,
    ):
        monkeypatch.setenv(variable, proxy_url)
        use_qdrant_url(target_url.replace("http://", "https://"))
        with pytest.raises(store.RetrievalError):
            _run(store.get_client())
    assert proxy_seen == []
    assert target_seen


@pytest.mark.parametrize("client_name", ["get_client", "build_client"])
@pytest.mark.parametrize("variable", PROXY_VARIABLES)
@pytest.mark.parametrize("scheme", ["socks5", "ftp"])
def test_unusable_proxy_settings_change_nothing(
    monkeypatch, no_proxy_settings, use_qdrant_url, scheme, variable, client_name
):
    """Catches a socks5 or ftp proxy value that breaks client construction or diverts requests."""
    seen: list = []
    with (
        _serving(_counting_handler(seen)) as proxy_url,
        _serving(_fixed_handler(HEALTHY_BODY, "application/json")) as url,
    ):
        monkeypatch.setenv(variable, proxy_url.replace("http://", f"{scheme}://"))
        use_qdrant_url(url)
        assert _query_with(client_name) == []
    assert seen == []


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
