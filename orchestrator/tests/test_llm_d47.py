"""Tests for orchestrator.llm: ensure_configured, default models, empty content, deadline gate."""

import json
from types import SimpleNamespace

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
BOLT = "nvidia/nemotron-3.5-bolt-e4b"
ULTRA = "nvidia/nemotron-3-ultra-550b-a55b"
NO_THINKING = {"enable_thinking": False}
SYSTEM = "You are a test."
USER = "Say hi."
VALID = '{"answer_text": "a"}'
ATTEMPT = 20.0
START = 1000.0
MARKER = "secret reasoning marker"


class Answer(BaseModel):
    answer_text: str


def _no_request(request):
    pytest.fail("no request expected")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """Clean LLM env, forbid any request and never sleep for real."""
    for name in ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(llm, "_transport", httpx.MockTransport(_no_request))
    monkeypatch.setattr(llm, "_sleep", lambda seconds: None)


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
    """A missing setting raises not_configured with the documented text and sends nothing."""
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


# ---- helpers ----------------------------------------------------------------------------------


class Clock:
    """Fake monotonic clock: moves only when advance() or sleep() is called."""

    def __init__(self):
        self.now = START
        self.sleeps = []

    def advance(self, seconds):
        self.now += seconds

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.advance(seconds)


class Script:
    """MockTransport handler: pops scripted replies, records requests, optionally ticks a clock."""

    def __init__(self, items, clock=None):
        self.items = list(items)
        self.requests = []
        self.clock = clock

    def __call__(self, request):
        self.requests.append(SimpleNamespace(body=json.loads(request.content)))
        if self.clock is not None:
            self.clock.advance(1.0)
        if not self.items:
            pytest.fail("more requests than scripted")
        return self.items.pop(0)


def ok(content, **extra):
    return httpx.Response(200, json={"choices": [{"message": {"content": content, **extra}}]})


@pytest.fixture
def script(monkeypatch):
    def install(*items, clock=None):
        s = Script(items, clock)
        monkeypatch.setattr(llm, "_transport", httpx.MockTransport(s))
        return s

    return install


@pytest.fixture
def nvidia(monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", KEY)


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(llm, "_monotonic", lambda: c.now)
    monkeypatch.setattr(llm, "_sleep", c.sleep)
    return c


def text(**kw):
    return llm.complete_text(SYSTEM, USER, **kw)


def js(**kw):
    return llm.complete_json(SYSTEM, USER, Answer, **kw)


def error_of(call, **kw):
    with pytest.raises(llm.LLMError) as ei:
        call(**kw)
    return ei.value


# ---- default models and chat_template_kwargs ------------------------------------------------


def test_fast_default_has_no_template_kwargs(script, nvidia):
    """Fails if the default fast model is not the bolt id or it carries chat_template_kwargs."""
    s = script(ok("hi"))
    text()
    assert s.requests[0].body["model"] == BOLT
    assert "chat_template_kwargs" not in s.requests[0].body


def test_strong_default_disables_thinking(script, nvidia):
    """Fails if the strong default is not ultra or the kwargs differ from enable_thinking false."""
    s = script(ok("hi"))
    text(tier="strong")
    body = s.requests[0].body
    assert body["model"] == ULTRA
    assert body["chat_template_kwargs"] == NO_THINKING
    assert body["chat_template_kwargs"]["enable_thinking"] is False


def test_kwargs_follow_model_id_not_tier(script, nvidia, monkeypatch):
    """Fails if the key is keyed on the tier: ultra on fast gets it, bolt on strong does not."""
    monkeypatch.setenv("SF_LLM_FAST_MODEL", ULTRA)
    monkeypatch.setenv("SF_LLM_STRONG_MODEL", BOLT)
    s = script(ok("a"), ok("b"))
    text(tier="fast")
    text(tier="strong")
    assert s.requests[0].body["model"] == ULTRA
    assert s.requests[0].body["chat_template_kwargs"] == NO_THINKING
    assert s.requests[1].body["model"] == BOLT
    assert "chat_template_kwargs" not in s.requests[1].body


def test_kwargs_not_sent_for_openai_compatible(script, monkeypatch):
    """Fails if the key is sent to a non-nvidia provider that serves the ultra id."""
    monkeypatch.setenv("SF_LLM_PROVIDER", "openai_compatible")
    monkeypatch.setenv("SF_LLM_BASE_URL", "https://llm.example.test/v1")
    monkeypatch.setenv("SF_LLM_STRONG_MODEL", ULTRA)
    s = script(ok("hi"))
    text(tier="strong")
    assert s.requests[0].body["model"] == ULTRA
    assert "chat_template_kwargs" not in s.requests[0].body


def test_kwargs_not_sent_in_local_mode(script, monkeypatch):
    """Fails if local mode (Ollama) receives the key for a local model named like ultra."""
    monkeypatch.setenv("SF_LLM_LOCAL_MODEL", ULTRA)
    s = script(ok("hi"))
    text(tier="strong", mode="local")
    assert s.requests[0].body["model"] == ULTRA
    assert "chat_template_kwargs" not in s.requests[0].body


def test_json_strong_request_and_repair_both_carry_kwargs(script, nvidia):
    """Fails if the repair request drops chat_template_kwargs on the strong tier."""
    s = script(ok("not json"), ok(VALID))
    assert js(tier="strong") == Answer(answer_text="a")
    assert [r.body["chat_template_kwargs"] for r in s.requests] == [NO_THINKING, NO_THINKING]


# ---- empty content resend ---------------------------------------------------------------------


@pytest.mark.parametrize("empty", [None, "", "  \n\t"], ids=["null", "empty", "whitespace"])
@pytest.mark.parametrize(
    ("given", "resent"),
    [(None, 2048), (77, 154), (3000, 4096)],
    ids=["default", "small", "capped"],
)
def test_empty_content_is_resent_once_with_more_tokens(script, nvidia, empty, given, resent):
    """Fails if empty content is not resent once, same messages, at min(2 x max_tokens, 4096)."""
    s = script(ok(empty), ok("hello"))
    kw = {} if given is None else {"max_tokens": given}
    assert text(**kw) == "hello"
    first, second = (r.body for r in s.requests)
    assert first["max_tokens"] == (1024 if given is None else given)
    assert second["max_tokens"] == resent
    assert second["messages"] == first["messages"]


def test_empty_twice_is_bad_output_after_two_requests(script, nvidia):
    """Fails if a second empty reply is returned or resent a third time."""
    s = script(ok(""), ok(None))
    assert error_of(text).kind == "bad_output"
    assert len(s.requests) == 2


def test_reasoning_content_is_never_read_or_returned(script, nvidia):
    """Fails if reasoning_content is used as the answer or leaks into the error text."""
    s = script(ok(None, reasoning_content=MARKER), ok(None, reasoning_content=MARKER))
    err = error_of(text)
    assert err.kind == "bad_output"
    assert MARKER not in str(err)
    assert len(s.requests) == 2


def test_reasoning_then_ok_returns_the_content(script, nvidia):
    """Fails if the resend reply is dropped in favour of the reasoning text."""
    script(ok(None, reasoning_content=MARKER), ok("ok"))
    assert text() == "ok"


def test_json_empty_then_valid_is_parsed_after_one_resend(script, nvidia):
    """Fails if complete_json repairs instead of resending, or resends at the wrong size."""
    s = script(ok(""), ok(VALID))
    assert js() == Answer(answer_text="a")
    assert [r.body["max_tokens"] for r in s.requests] == [1024, 2048]


def test_json_empty_twice_is_bad_output_without_repair(script, nvidia):
    """Fails if an empty resend triggers a repair call."""
    s = script(ok(None), ok("  "))
    assert error_of(js).kind == "bad_output"
    assert len(s.requests) == 2


def test_json_repair_gets_its_own_resend(script, nvidia):
    """Fails if the repair starts above 1024 or its empty reply is not resent at 2048."""
    s = script(ok("not json"), ok(""), ok(VALID))
    assert js() == Answer(answer_text="a")
    assert [r.body["max_tokens"] for r in s.requests] == [1024, 1024, 2048]


@pytest.mark.parametrize("content", [5, [], {"a": 1}, True], ids=["int", "list", "dict", "bool"])
def test_non_string_content_is_final(script, nvidia, content):
    """Fails if a non-string, non-null content is resent or repaired."""
    s = script(ok(content))
    assert error_of(text).kind == "bad_output"
    assert len(s.requests) == 1


def test_json_non_string_content_is_final(script, nvidia):
    """Fails if complete_json repairs content that is not a string."""
    s = script(ok(5))
    assert error_of(js).kind == "bad_output"
    assert len(s.requests) == 1


def test_envelope_without_content_key_is_final(script, nvidia):
    """Fails if a message with no content key is treated as empty and resent."""
    s = script(httpx.Response(200, json={"choices": [{"message": {}}]}))
    assert error_of(text).kind == "bad_output"
    assert len(s.requests) == 1


# ---- deadline gate (fake clock) ---------------------------------------------------------------


@pytest.mark.parametrize("call", [text, js], ids=["text", "json"])
def test_no_time_for_first_attempt_is_timeout(script, nvidia, clock, call):
    """Fails if a request is sent or a sleep taken with less than ATTEMPT_TIMEOUT_S left."""
    s = script()
    err = error_of(call, deadline=clock.now + ATTEMPT - 0.001)
    assert err.kind == "timeout"
    assert s.requests == []
    assert clock.sleeps == []


def test_exact_attempt_time_is_enough(script, nvidia, clock):
    """Fails if the gate uses > instead of >= at exactly ATTEMPT_TIMEOUT_S left."""
    s = script(ok("hi"), clock=clock)
    assert text(deadline=clock.now + ATTEMPT) == "hi"
    assert len(s.requests) == 1


@pytest.mark.parametrize(("status", "kind"), [(429, "rate_limited"), (503, "http")])
def test_retry_refused_before_the_backoff_sleep(script, nvidia, clock, status, kind):
    """Fails if the gate runs after the sleep or the first attempt's error is replaced."""
    s = script(httpx.Response(status), clock=clock)
    err = error_of(text, deadline=clock.now + 1.0 + ATTEMPT)
    assert err.kind == kind
    assert len(s.requests) == 1
    assert clock.sleeps == []


def test_second_retry_needs_four_seconds_backoff(script, nvidia, clock):
    """Fails if the gate uses a fixed 1 s backoff instead of 4 s for the second retry."""
    s = script(httpx.Response(429), httpx.Response(429), clock=clock)
    err = error_of(text, deadline=clock.now + 25.0)
    assert err.kind == "rate_limited"
    assert len(s.requests) == 2
    assert clock.sleeps == [llm.RETRY_BACKOFF_S[0]]


def test_stopped_json_repair_is_bad_output(script, nvidia, clock):
    """Fails if a gate-stopped repair raises timeout or sends the repair anyway."""
    s = script(ok("not json"), clock=clock)
    err = error_of(js, deadline=clock.now + ATTEMPT + 0.5)
    assert err.kind == "bad_output"
    assert len(s.requests) == 1


@pytest.mark.parametrize("call", [text, js], ids=["text", "json"])
def test_stopped_empty_resend_is_bad_output(script, nvidia, clock, call):
    """Fails if a gate-stopped resend raises timeout or sends the resend anyway."""
    s = script(ok(""), clock=clock)
    err = error_of(call, deadline=clock.now + ATTEMPT + 0.5)
    assert err.kind == "bad_output"
    assert len(s.requests) == 1


def test_rate_limit_inside_repair_keeps_its_kind_when_retry_refused(script, nvidia, clock):
    """Fails if a refused retry inside the repair becomes bad_output instead of rate_limited."""
    s = script(ok("not json"), httpx.Response(429), clock=clock)
    err = error_of(js, deadline=clock.now + 22.0)
    assert err.kind == "rate_limited"
    assert len(s.requests) == 2
    assert clock.sleeps == []


def test_stub_ignores_a_passed_deadline(monkeypatch, clock):
    """Fails if the stub provider applies the deadline gate."""
    monkeypatch.setenv("SF_LLM_PROVIDER", "stub")
    monkeypatch.setattr(llm, "stub", llm.StubLLM(["hi", VALID]))
    assert text(deadline=clock.now - 100.0) == "hi"
    assert js(deadline=clock.now - 100.0) == Answer(answer_text="a")
