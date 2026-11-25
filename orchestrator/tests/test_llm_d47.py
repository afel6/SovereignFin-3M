"""Tests for orchestrator.llm: ensure_configured and the deadline keyword."""

import httpx
import pytest
from pydantic import BaseModel

import orchestrator.llm as llm

KEY = "nvapi" + "-" + "k" * 40
LOCAL_MSG = "Local mode is not configured on this machine."
NVIDIA_MSG = "Cloud mode is not configured: set NVIDIA_API_KEY."
COMPAT_MSG = "Cloud mode is not configured: set SF_LLM_BASE_URL and SF_LLM_API_KEY."
UNKNOWN_MSG = (
    "Cloud mode is not configured: set SF_LLM_PROVIDER to nvidia, openai_compatible or stub."
)
ENV_VARS = (
    "SF_LLM_PROVIDER",
    "NVIDIA_API_KEY",
    "SF_LLM_BASE_URL",
    "SF_LLM_API_KEY",
    "SF_LLM_LOCAL_MODEL",
    "SF_LLM_FAST_MODEL",
    "SF_LLM_STRONG_MODEL",
    "OLLAMA_HOST",
)


class Answer(BaseModel):
    answer_text: str


def _no_request(request):
    pytest.fail("no request expected")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """Clean LLM env and forbid any request."""
    for name in ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(llm, "_transport", httpx.MockTransport(_no_request))


@pytest.mark.parametrize(
    ("env", "mode", "message"),
    [
        ({}, "local", LOCAL_MSG),
        ({"SF_LLM_PROVIDER": "stub", "SF_LLM_LOCAL_MODEL": ""}, "local", LOCAL_MSG),
        ({}, "cloud", NVIDIA_MSG),
        ({"NVIDIA_API_KEY": ""}, "cloud", NVIDIA_MSG),
        ({"SF_LLM_PROVIDER": "openai_compatible"}, "cloud", COMPAT_MSG),
        ({"SF_LLM_PROVIDER": "NVIDIA", "NVIDIA_API_KEY": KEY}, "cloud", UNKNOWN_MSG),
    ],
    ids=["local", "local-ignores-stub", "nvidia", "nvidia-empty-key", "compat", "unknown"],
)
def test_ensure_configured_raises_the_exact_text(monkeypatch, env, mode, message):
    """A missing setting raises not_configured with the §3/D31 text and sends nothing."""
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(llm.LLMError) as ei:
        llm.ensure_configured(mode)
    assert ei.value.kind == "not_configured"
    assert str(ei.value) == message


def test_ensure_configured_defaults_to_cloud():
    """With no argument the cloud provider is checked (nvidia without a key)."""
    with pytest.raises(llm.LLMError) as ei:
        llm.ensure_configured()
    assert str(ei.value) == NVIDIA_MSG


@pytest.mark.parametrize(
    ("env", "mode"),
    [
        ({"NVIDIA_API_KEY": KEY}, "cloud"),
        ({"SF_LLM_PROVIDER": "openai_compatible", "SF_LLM_BASE_URL": "https://x.test/v1"}, "cloud"),
        ({"SF_LLM_PROVIDER": "stub"}, "cloud"),
        ({"SF_LLM_LOCAL_MODEL": "m"}, "local"),
    ],
    ids=["nvidia", "compat", "stub", "local"],
)
def test_ensure_configured_passes_without_a_request(monkeypatch, env, mode):
    """A configured mode returns None; the transport fails the test on any request."""
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert llm.ensure_configured(mode) is None


def test_deadline_keyword_is_accepted(monkeypatch):
    """complete_text and complete_json take deadline= without a TypeError."""
    monkeypatch.setenv("SF_LLM_PROVIDER", "stub")
    monkeypatch.setattr(llm, "stub", llm.StubLLM(["hi", '{"answer_text": "a"}']))
    assert llm.complete_text("s", "u", deadline=None) == "hi"
    assert llm.complete_json("s", "u", Answer, deadline=1e12) == Answer(answer_text="a")
