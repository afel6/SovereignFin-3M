"""Tests for orchestrator.llm: SF_LLM_API_KEY travels only over https or straight to loopback."""

import base64
import json
import logging
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx
import pytest

import orchestrator.llm as llm

KEY = "sk" + "-" + "k" * 40
LLM_VARIABLES = (
    "SF_LLM_PROVIDER",
    "NVIDIA_API_KEY",
    "SF_LLM_BASE_URL",
    "SF_LLM_API_KEY",
    "SF_LLM_FAST_MODEL",
    "SF_LLM_STRONG_MODEL",
)
PROXY_VARIABLES = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY")
REPLY = json.dumps({"choices": [{"message": {"content": "hi"}}]}).encode("utf-8")


def _no_request(request):
    pytest.fail("no request expected")


@pytest.fixture(autouse=True)
def keyed_compat(monkeypatch):
    """openai_compatible with a key; any request fails the test unless a test allows one."""
    for name in LLM_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(llm, "_sleep", lambda _seconds: None)
    monkeypatch.setattr(llm, "_transport", httpx.MockTransport(_no_request))
    monkeypatch.setenv("SF_LLM_PROVIDER", "openai_compatible")
    monkeypatch.setenv("SF_LLM_API_KEY", KEY)


def text():
    return llm.complete_text("You are a test.", "Say hi.")


@pytest.mark.parametrize(
    "base",
    [
        "http://llm.example.test/v1",
        "http://10.0.0.5:8000/v1",
        "http://127.0.0.1.evil.example/v1",
        "http://localhost.evil.example/v1",
    ],
)
def test_key_is_never_sent_in_clear_text_to_another_machine(monkeypatch, base):
    """Fails if SF_LLM_API_KEY goes over plain http to a host other than this machine."""
    monkeypatch.setenv("SF_LLM_BASE_URL", base)
    with pytest.raises(llm.LLMError) as ei:
        text()
    assert ei.value.kind == "http"
    assert "SF_LLM_BASE_URL" in str(ei.value)
    assert base not in str(ei.value)


@pytest.mark.parametrize(
    "base",
    [
        "https://llm.example.test/v1",
        "http://127.0.0.1:1234/v1",
        "http://localhost:1234/v1",
        "http://[::1]:1234/v1",
    ],
)
def test_key_goes_over_https_or_to_this_machine(monkeypatch, base):
    """Fails if the clear-text check also refuses https or a server on this machine."""
    monkeypatch.setenv("SF_LLM_BASE_URL", base)
    seen = []

    def answer(request):
        seen.append(request.headers["authorization"])
        return httpx.Response(200, content=REPLY)

    monkeypatch.setattr(llm, "_transport", httpx.MockTransport(answer))
    assert text() == "hi"
    assert seen == ["Bearer " + KEY]


class _Recorder(BaseHTTPRequestHandler):
    """Answers every POST with one chat reply and records its request line and headers."""

    def do_POST(self):
        self.server.seen.append((self.requestline, dict(self.headers)))
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(REPLY)))
        self.end_headers()
        self.wfile.write(REPLY)

    def log_message(self, *args):
        """Keep the test output free of access lines."""


@pytest.fixture
def server():
    """Start recording HTTP servers on 127.0.0.1; all are stopped after the test."""
    started = []

    def start():
        srv = HTTPServer(("127.0.0.1", 0), _Recorder)
        srv.seen = []
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        started.append(srv)
        return srv

    yield start
    for srv in started:
        srv.shutdown()
        srv.server_close()


@pytest.mark.parametrize("variable", ["HTTP_PROXY", "ALL_PROXY"])
def test_keyed_plain_http_never_goes_through_a_proxy(monkeypatch, server, variable):
    """Fails if a proxy taken from the environment receives a keyed plain-http request."""
    target, proxy = server(), server()
    for name in PROXY_VARIABLES:
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    monkeypatch.setenv(variable, f"http://127.0.0.1:{proxy.server_port}")
    monkeypatch.setenv("SF_LLM_BASE_URL", f"http://127.0.0.1:{target.server_port}/v1")
    monkeypatch.setattr(llm, "_transport", None)
    assert text() == "hi"
    assert proxy.seen == []
    assert [headers["Authorization"] for _, headers in target.seen] == ["Bearer " + KEY]


USERINFO_BASE = "zq7user:zq7p%40ss@"
FORMS = (
    "zq7user",
    "zq7p%40ss",
    "zq7p@ss",
    base64.b64encode(b"zq7user:zq7p@ss").decode("ascii"),
)


def _direct(monkeypatch):
    """Send for real: no stand-in transport and no proxy from the environment."""
    for name in PROXY_VARIABLES:
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    monkeypatch.setattr(llm, "_transport", None)


def _leaks(*parts):
    return [form for form in FORMS if any(form in part for part in parts)]


@pytest.mark.parametrize(
    ("path", "line"),
    [
        ("/v1?api-version=2024-01", "POST /v1/chat/completions?api-version=2024-01 HTTP/1.1"),
        (
            "/a/../v1/./x?api-version=2024-01",
            "POST /a/../v1/./x/chat/completions?api-version=2024-01 HTTP/1.1",
        ),
        ("/v1/..", "POST /v1/../chat/completions HTTP/1.1"),
        ("/v1:x;y,z@!$*+", "POST /v1:x;y,z@!$*+/chat/completions HTTP/1.1"),
        ("/v1/é b", "POST /v1/%C3%A9%20b/chat/completions HTTP/1.1"),
    ],
)
def test_request_target_joins_path_and_keeps_it_as_written(monkeypatch, server, path, line):
    """Fails if the base path is resolved or the query moves or extra characters are encoded."""
    target = server()
    _direct(monkeypatch)
    monkeypatch.setenv("SF_LLM_BASE_URL", f"http://127.0.0.1:{target.server_port}" + path)
    assert text() == "hi"
    assert [seen_line for seen_line, _ in target.seen] == [line]
    assert [h["Authorization"] for _, h in target.seen] == ["Bearer " + KEY]


def test_userinfo_is_stripped_before_sending_through_a_transport(monkeypatch):
    """Fails if base URL userinfo reaches the request URL or any header."""
    monkeypatch.setenv("SF_LLM_BASE_URL", "https://" + USERINFO_BASE + "llm.example.test/v1")
    seen = []

    def answer(request):
        seen.append(request)
        return httpx.Response(200, content=REPLY)

    monkeypatch.setattr(llm, "_transport", httpx.MockTransport(answer))
    assert text() == "hi"
    assert [r.headers.get_list("authorization") for r in seen] == [["Bearer " + KEY]]
    assert [str(r.url) for r in seen] == ["https://llm.example.test/v1/chat/completions"]
    values = [str(r.url).lower() for r in seen]
    values += [v.lower() for r in seen for v in r.headers.values()]
    assert _leaks(*values) == []
    assert not any("basic" in v for v in values)


def test_keyless_request_with_userinfo_sends_no_authorization(monkeypatch, server):
    """Fails if base URL userinfo becomes Basic auth when SF_LLM_API_KEY is unset."""
    target = server()
    _direct(monkeypatch)
    monkeypatch.delenv("SF_LLM_API_KEY")
    monkeypatch.setenv(
        "SF_LLM_BASE_URL", f"http://{USERINFO_BASE}127.0.0.1:{target.server_port}/v1"
    )
    assert text() == "hi"
    ((line, headers),) = target.seen
    assert [k for k in headers if k.lower() == "authorization"] == []
    assert _leaks(line, *headers.values()) == []


def test_keyed_request_with_userinfo_sends_only_the_bearer_key(monkeypatch, server):
    """Fails if base URL userinfo replaces or joins the Bearer key on the wire."""
    target = server()
    _direct(monkeypatch)
    monkeypatch.setenv(
        "SF_LLM_BASE_URL", f"http://{USERINFO_BASE}127.0.0.1:{target.server_port}/v1"
    )
    assert text() == "hi"
    assert [h["Authorization"] for _, h in target.seen] == ["Bearer " + KEY]


def _closed_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _answer_with(status):
    return httpx.MockTransport(lambda request: httpx.Response(status, content=REPLY))


@pytest.mark.parametrize(
    "case", ["success", "unauthorized", "refused_clear_text", "connect_failure"]
)
def test_userinfo_appears_in_no_error_and_no_log(monkeypatch, caplog, case):
    """Fails if base URL userinfo shows up in an LLMError message or any log record."""
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="httpx")
    scheme, host = "https", "llm.example.test"
    if case == "success":
        monkeypatch.setattr(llm, "_transport", _answer_with(200))
    elif case == "unauthorized":
        monkeypatch.setattr(llm, "_transport", _answer_with(401))
    elif case == "refused_clear_text":
        scheme = "http"
    else:
        _direct(monkeypatch)
        scheme, host = "http", f"127.0.0.1:{_closed_port()}"
    monkeypatch.setenv("SF_LLM_BASE_URL", f"{scheme}://{USERINFO_BASE}{host}/v1")
    message = ""
    if case == "success":
        assert text() == "hi"
    else:
        with pytest.raises(llm.LLMError) as ei:
            text()
        assert ei.value.kind == "http"
        message = str(ei.value)
    records = [r.getMessage() for r in caplog.records]
    assert _leaks(message, caplog.text, *records) == []
