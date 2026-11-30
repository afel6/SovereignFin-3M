"""The /ask server reaches loopback only, apart from the one LLM host a cloud request names.

`blocked_network` records every non-loopback host the process tries to resolve or connect to.
"""

import ipaddress
import logging
import socket
from pathlib import Path

import pytest

import orchestrator.llm
from orchestrator.tests.conftest import CANNED
from rag_engine import store

ROOT = Path(__file__).resolve().parents[2]
PROXY_VARIABLES = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY")
NVIDIA_HOST = "integrate.api.nvidia.com"
FAKE_NVIDIA_KEY = "nvapi-" + "Q7" * 20
LLM_UNAVAILABLE = {"detail": "LLM unavailable"}
PROXY_URL = "http://proxy.example:3128"


def _is_loopback_ip(host: str) -> bool:
    try:
        return ipaddress.ip_address(host.split("%")[0]).is_loopback
    except ValueError:
        return False


def _is_loopback_name(host: object) -> bool:
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    if host is None:
        return True
    return isinstance(host, str) and (host == "localhost" or _is_loopback_ip(host))


@pytest.fixture
def blocked_network(monkeypatch: pytest.MonkeyPatch) -> set[str]:
    """Allow loopback only; return the set that collects every other host tried."""
    for name in PROXY_VARIABLES:
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    recorded: set[str] = set()
    real_getaddrinfo = socket.getaddrinfo
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex

    def getaddrinfo(host, *args, **kwargs):
        if _is_loopback_name(host):
            return real_getaddrinfo(host, *args, **kwargs)
        recorded.add(host.decode() if isinstance(host, bytes) else str(host))
        raise socket.gaierror(socket.EAI_NONAME, "network blocked")

    def guard(real):
        def connect(self, address):
            if not isinstance(address, tuple) or _is_loopback_ip(str(address[0])):
                return real(self, address)
            recorded.add(str(address[0]))
            raise ConnectionRefusedError("network blocked")

        return connect

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(socket.socket, "connect", guard(real_connect))
    monkeypatch.setattr(socket.socket, "connect_ex", guard(real_connect_ex))
    return recorded


@pytest.mark.parametrize("flow_name", list(CANNED))
def test_stub_flows_contact_no_host(
    flow_name, blocked_network, app_client, stub_llm, fake_engines
) -> None:
    flow = CANNED[flow_name]
    stub_llm(list(flow.replies))
    fake_engines.returns.update(flow.returns)

    response = app_client.post("/ask", json={"question": flow.question})

    assert response.status_code == 200
    assert blocked_network == set()


def test_cloud_request_reaches_only_the_nvidia_host(
    blocked_network, app_client, fake_engines, monkeypatch, caplog
) -> None:
    # The key is set after startup, so the log filter built at startup does not know it.
    monkeypatch.setenv("SF_LLM_PROVIDER", "nvidia")
    monkeypatch.setenv("NVIDIA_API_KEY", FAKE_NVIDIA_KEY)
    monkeypatch.delenv("SF_LLM_BASE_URL", raising=False)
    monkeypatch.delenv("SF_LLM_API_KEY", raising=False)
    monkeypatch.setattr(orchestrator.llm, "_sleep", lambda seconds: None)
    caplog.set_level(logging.DEBUG)

    response = app_client.post("/ask", json={"question": CANNED["rag"].question})

    assert response.status_code == 503
    assert response.json() == LLM_UNAVAILABLE
    assert blocked_network == {NVIDIA_HOST}
    assert FAKE_NVIDIA_KEY not in response.text
    assert FAKE_NVIDIA_KEY not in caplog.text
    assert all(FAKE_NVIDIA_KEY not in record.getMessage() for record in caplog.records)


@pytest.fixture
def real_engine_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run from the repo root (the model cache path is relative) with models offline."""
    import os

    assert os.environ.get("DATABASE_URL"), (
        "DATABASE_URL is not set: export the reader URL (see .env.example) to run needs_data tests."
    )
    monkeypatch.chdir(ROOT)
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")


@pytest.mark.needs_data
@pytest.mark.parametrize("flow_name", ["rag", "sql"])
def test_real_engines_contact_only_loopback(
    flow_name, blocked_network, real_engine_env, app_client, stub_llm
) -> None:
    # libpq opens its own C sockets, which the patch cannot see: Postgres relies on the
    # loopback check the lifespan makes on DATABASE_URL.
    flow = CANNED[flow_name]
    stub_llm(list(flow.replies))

    response = app_client.post("/ask", json={"question": flow.question})

    assert response.status_code == 200
    assert tuple(response.json()["route"]) == flow.expected_route
    assert blocked_network == set()


@pytest.mark.needs_data
@pytest.mark.parametrize("variable", ["HTTP_PROXY", "ALL_PROXY"])
def test_real_retrieval_bypasses_a_proxy_from_the_environment(
    variable, blocked_network, real_engine_env, app_client, stub_llm, monkeypatch
) -> None:
    # Query vectors go straight to the loopback Qdrant, never to a proxy named in the environment.
    monkeypatch.setenv(variable, PROXY_URL)
    store.get_client.cache_clear()
    flow = CANNED["rag"]
    stub_llm(list(flow.replies))
    try:
        response = app_client.post("/ask", json={"question": flow.question})
    finally:
        store.get_client.cache_clear()

    assert blocked_network == set()
    assert response.status_code == 200
