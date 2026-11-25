"""Tests for orchestrator.llm's HTTP client setup: invalid URLs, bad proxy or TLS settings, and
which hosts go through a configured proxy.

The real transport is used, and every proxy variable from the machine is cleared first so only the
value a test sets is read. Proxy routing is shown with stand-in servers on loopback.
"""

import json
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import orchestrator.llm as llm

KEY = "nvapi" + "-" + "k" * 40
PROXY_PASSWORD = "proxy" + "pass" + "word42"
LLM_VARIABLES = (
    "SF_LLM_PROVIDER",
    "NVIDIA_API_KEY",
    "SF_LLM_BASE_URL",
    "SF_LLM_API_KEY",
    "SF_LLM_LOCAL_MODEL",
    "SF_LLM_FAST_MODEL",
    "SF_LLM_STRONG_MODEL",
    "OLLAMA_HOST",
)
CLIENT_VARIABLES = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "SSL_CERT_FILE")


def _no_retry(seconds):
    pytest.fail("an http error must not be retried")


@pytest.fixture(autouse=True)
def client_env(monkeypatch):
    """Real transport, no LLM, proxy or TLS settings from the machine (either case), no retries."""
    for name in LLM_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    for name in CLIENT_VARIABLES:
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    monkeypatch.setattr(llm, "_transport", None)
    monkeypatch.setattr(llm, "_sleep", _no_retry)


def text():
    return llm.complete_text("You are a test.", "Say hi.")


@pytest.mark.parametrize("key", ["", KEY])
@pytest.mark.parametrize(
    "base",
    ["ftp://llm.example.test/v1", "not a url", "http://[::1", "http://llm.example.test/\udc80"],
)
def test_invalid_base_url_is_http_naming_variable(monkeypatch, base, key):
    """A bad SF_LLM_BASE_URL fails before any network use, naming the variable."""
    monkeypatch.setenv("SF_LLM_PROVIDER", "openai_compatible")
    monkeypatch.setenv("SF_LLM_BASE_URL", base)
    monkeypatch.setenv("SF_LLM_API_KEY", key)
    with pytest.raises(llm.LLMError) as ei:
        text()
    assert ei.value.kind == "http"
    assert "SF_LLM_BASE_URL" in str(ei.value)


def test_missing_ca_file_is_http_without_key(monkeypatch, tmp_path):
    """Fails if an OS error while building the client (missing SSL_CERT_FILE) escapes as a crash."""
    monkeypatch.setenv("NVIDIA_API_KEY", KEY)
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "missing-ca.pem"))
    with pytest.raises(llm.LLMError) as ei:
        text()
    assert ei.value.kind == "http"
    assert "SSL_CERT_FILE" in str(ei.value)
    assert KEY not in str(ei.value)


@pytest.mark.parametrize(
    "proxy",
    [
        # socks5 needs the optional socksio package (ImportError); ftp is no proxy scheme
        # (ValueError); a port that is not a number is no URL (httpx.InvalidURL).
        "socks5://user:" + PROXY_PASSWORD + "@127.0.0.1:9",
        "ftp://user:" + PROXY_PASSWORD + "@127.0.0.1:9",
        "http://user:" + PROXY_PASSWORD + "@127.0.0.1:80a",
    ],
    ids=["socks5", "ftp", "bad-port"],
)
def test_bad_proxy_setting_is_http_without_secrets(monkeypatch, proxy):
    """Fails if an error while building the client escapes as ImportError or ValueError (a 500 in
    /ask instead of 503), or if the message shows the key or the proxy credentials."""
    monkeypatch.setenv("NVIDIA_API_KEY", KEY)
    monkeypatch.setenv("HTTPS_PROXY", proxy)
    with pytest.raises(llm.LLMError) as ei:
        text()
    message = str(ei.value)
    assert ei.value.kind == "http"
    assert "HTTPS_PROXY" in message
    formatted = "".join(traceback.format_exception(ei.value))
    for shown in (message, formatted):
        assert KEY not in shown
        assert PROXY_PASSWORD not in shown
    # The report's own funcargs include this test's `proxy` argument, so only the key is checked.
    assert KEY not in str(ei.getrepr(funcargs=True))


JOIN_SECONDS = 60


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.server.paths.append(self.path)
        body = json.dumps({"choices": [{"message": {"content": self.server.reply}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


def _serve(reply):
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.paths, server.reply = [], reply
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def _stopped(server, thread):
    server.shutdown()
    server.server_close()
    thread.join(JOIN_SECONDS)


@pytest.fixture
def llm_server():
    server, thread = _serve("direct")
    yield server
    _stopped(server, thread)


@pytest.fixture
def proxy_server():
    server, thread = _serve("via proxy")
    yield server
    _stopped(server, thread)


@pytest.mark.parametrize("variable", ["HTTP_PROXY", "ALL_PROXY"])
@pytest.mark.parametrize("endpoint", ["local", "compatible"])
def test_loopback_llm_host_bypasses_proxy(
    monkeypatch, llm_server, proxy_server, variable, endpoint
):
    """Fails if a client sends a loopback LLM request through the configured proxy."""
    monkeypatch.setenv(variable, f"http://127.0.0.1:{proxy_server.server_port}")
    port = llm_server.server_port
    if endpoint == "local":
        monkeypatch.setenv("SF_LLM_LOCAL_MODEL", "llama3")
        monkeypatch.setenv("OLLAMA_HOST", f"http://127.0.0.1:{port}")
        mode = "local"
    else:
        monkeypatch.setenv("SF_LLM_PROVIDER", "openai_compatible")
        monkeypatch.setenv("SF_LLM_BASE_URL", f"http://127.0.0.1:{port}/v1")
        mode = "cloud"
    reply = llm.complete_text("You are a test.", "Say hi.", mode=mode)
    assert reply == "direct"
    assert llm_server.paths == ["/v1/chat/completions"]
    assert proxy_server.paths == []


def test_non_loopback_llm_host_still_uses_proxy(monkeypatch, proxy_server):
    """Fails if a client drops the configured proxy for every host, not only loopback ones."""
    monkeypatch.setenv("SF_LLM_PROVIDER", "openai_compatible")
    monkeypatch.setenv("SF_LLM_BASE_URL", "http://llm.example.test/v1")
    monkeypatch.setenv("HTTP_PROXY", f"http://127.0.0.1:{proxy_server.server_port}")
    assert text() == "via proxy"
    assert proxy_server.paths == ["http://llm.example.test/v1/chat/completions"]


def test_proxy_gets_the_base_path_as_written_with_its_query(monkeypatch, proxy_server):
    """Fails if the proxy's absolute-form target loses dot segments or the query, or is relative."""
    monkeypatch.setenv("SF_LLM_PROVIDER", "openai_compatible")
    monkeypatch.setenv("SF_LLM_BASE_URL", "http://llm.example.test/a/../v1?api-version=2024-01")
    monkeypatch.setenv("HTTP_PROXY", f"http://127.0.0.1:{proxy_server.server_port}")
    assert text() == "via proxy"
    expected = "http://llm.example.test/a/../v1/chat/completions?api-version=2024-01"
    assert proxy_server.paths == [expected]


def test_invalid_ollama_host_is_http_naming_variable(monkeypatch):
    """Fails if an invalid OLLAMA_HOST escapes as an httpx error or names the proxy variables."""
    monkeypatch.setenv("SF_LLM_LOCAL_MODEL", "llama3")
    monkeypatch.setenv("OLLAMA_HOST", "http://[::1")
    with pytest.raises(llm.LLMError) as ei:
        llm.complete_text("You are a test.", "Say hi.", mode="local")
    assert ei.value.kind == "http"
    assert "OLLAMA_HOST" in str(ei.value)
    assert "PROXY" not in str(ei.value)
