"""On error paths the server writes no secret and no traceback to its logs."""

import logging

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from database.queries import QueryError
from orchestrator.app import create_app
from orchestrator.llm import LLMError
from orchestrator.tests.conftest import CANNED
from rag_engine.store import RetrievalError

FAKE_KEY = "nvapi-" + "Z9" * 20
FAKE_PASSWORD = "Pw" + "x7Q2" * 4
FAKE_URL = "postgresql://sf_reader:" + FAKE_PASSWORD + "@127.0.0.1:5432/sovereignfin"
SECRETS = (FAKE_KEY, FAKE_URL, FAKE_PASSWORD)
LEAKY = f"failed for {FAKE_URL} using {FAKE_KEY}"

# (flow, engine, error to raise or None, scripted LLM error or None, status, detail, logged text)
ROWS = {
    "engine bug": (
        "rag",
        "search",
        RuntimeError(LEAKY),
        None,
        500,
        "Internal error",
        "RuntimeError",
    ),
    "qdrant down": ("rag", "search", RetrievalError(LEAKY), None, 503, "Qdrant unavailable", ""),
    "postgres down": ("sql", "run_named", QueryError(LEAKY), None, 503, "Postgres unavailable", ""),
    "llm down": ("rag", "", None, LLMError("http", LEAKY), 503, "LLM unavailable", ""),
}


def _set_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NVIDIA_API_KEY", FAKE_KEY)
    monkeypatch.setenv("DATABASE_URL", FAKE_URL)


def _assert_clean(text: str, caplog: pytest.LogCaptureFixture) -> None:
    for secret in SECRETS:
        assert secret not in text
        assert secret not in caplog.text
        assert all(secret not in record.getMessage() for record in caplog.records)
    assert "Traceback" not in caplog.text


@pytest.mark.parametrize("row", list(ROWS))
def test_error_paths_log_no_secret_and_no_traceback(
    row, app_client, stub_llm, fake_engines, monkeypatch, caplog
) -> None:
    flow_name, engine, error, llm_error, status, detail, logged = ROWS[row]
    flow = CANNED[flow_name]
    # Set after startup, so the startup log filter does not know them: the code must not log them.
    _set_secrets(monkeypatch)
    caplog.set_level(logging.DEBUG)
    fake_engines.returns.update(flow.returns)
    if error is not None:
        fake_engines.returns[engine] = error
    stub_llm([llm_error] if llm_error else list(flow.replies))

    response = app_client.post("/ask", json={"question": flow.question})

    assert response.status_code == status
    assert response.json() == {"detail": detail}
    assert logged in caplog.text
    _assert_clean(response.text, caplog)


def test_failed_warm_up_logs_no_secret_and_no_traceback(fake_engines, monkeypatch, caplog) -> None:
    _set_secrets(monkeypatch)
    caplog.set_level(logging.DEBUG)
    fake_engines.returns["search"] = RetrievalError(LEAKY)
    app = create_app(checkpointer=InMemorySaver(), warm_up=True)

    with TestClient(app, base_url="http://127.0.0.1", raise_server_exceptions=False):
        pass

    ours = [r for r in caplog.records if r.name.startswith("orchestrator")]
    assert len([r for r in ours if r.levelno >= logging.WARNING]) <= 1
    _assert_clean("", caplog)
