"""Shared stand-ins for the backend tests: the LLM transport script, canned replies, env cleanup."""

import json
from collections.abc import Callable, Iterable
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from pydantic import BaseModel

import orchestrator.llm as llm

KEY = "nvapi" + "-" + "k" * 40
NVIDIA_URL = "https://integrate.api.nvidia.com/v1/chat/completions"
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
SERVER_ENV_VARS = (*ENV_VARS, "DATABASE_URL", "QDRANT_URL", "PGHOSTADDR", "PGSERVICE")
SYSTEM = "You are a test."
USER = "Say hi."
BASE_MESSAGES = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": USER}]
VALID = '{"answer_text": "hi", "score": 3}'


class Answer(BaseModel):
    answer_text: str
    score: int


def clear_env(monkeypatch: pytest.MonkeyPatch, names: Iterable[str]) -> None:
    """Delete each named environment variable for the test, whether or not it is set."""
    for name in names:
        monkeypatch.delenv(name, raising=False)


class Script:
    """MockTransport handler: pops scripted responses or exceptions and records each request."""

    def __init__(self, items: Iterable[Any], on_request: Callable[[], None] | None = None) -> None:
        self.items = list(items)
        self.requests: list[Any] = []
        self.on_request = on_request

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        self.requests.append(
            SimpleNamespace(url=str(request.url), headers=request.headers, body=body)
        )
        if self.on_request is not None:
            self.on_request()
        if not self.items:
            pytest.fail("more requests than scripted")
        item = self.items.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def no_request(request: httpx.Request) -> httpx.Response:
    pytest.fail("no request expected")


def ok(content: Any, **extra: Any) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": content, **extra}}]})


def text(**kw: Any) -> str:
    return llm.complete_text(SYSTEM, USER, **kw)


def js(**kw: Any) -> Answer:
    return llm.complete_json(SYSTEM, USER, Answer, **kw)
