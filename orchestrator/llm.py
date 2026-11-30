"""Chat client for the free hosted LLM (NVIDIA build API by default), OpenAI-compatible over httpx.

`complete_text` and `complete_json` follow docs/contracts.md section 3b. The provider and models
come from environment variables read at each call: SF_LLM_PROVIDER (nvidia, openai_compatible or
stub) for mode "cloud"; SF_LLM_LOCAL_MODEL and OLLAMA_HOST for mode "local". A key is sent only to
its own host, over https or to this machine's loopback, and no error message ever holds a key or a
configured URL. SF_LLM_PROVIDER=stub answers from the scripted `stub` (a `StubLLM`) without any
network call. A `deadline` (absolute `time.monotonic()`) stops any attempt that cannot finish first;
a set `cancelled` event stops `complete_json` before its next request, a stub one included.

This module imports only the standard library, pydantic and httpx, so any folder may import it.
"""

import ipaddress
import json
import os
import threading
import time
from collections import deque
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass, field
from typing import Literal, NamedTuple

import httpx
from pydantic import BaseModel, ValidationError

Tier = Literal["fast", "strong"]
Mode = Literal["cloud", "local"]
ErrorKind = Literal["not_configured", "rate_limited", "timeout", "bad_output", "http"]
Message = dict[str, str]

NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"
OLLAMA_DEFAULT_HOST = "http://127.0.0.1:11434"
CHAT_PATH = "chat/completions"
OLLAMA_CHAT_PATH = f"v1/{CHAT_PATH}"
DEFAULT_MODELS: dict[str, str] = {
    "fast": "nvidia/nemotron-3.5-bolt-e4b",
    "strong": "nvidia/nemotron-3-ultra-550b-a55b",
}
NO_THINKING_MODELS = frozenset({"nvidia/nemotron-3-ultra-550b-a55b"})
TIER_MODEL_VARIABLES = {"fast": "SF_LLM_FAST_MODEL", "strong": "SF_LLM_STRONG_MODEL"}
DEFAULT_MAX_TOKENS = 1024
MAX_RESEND_TOKENS = 4096
JSON_ROUNDS = 2  # complete_json: the request, then at most one repair
# Fixed decoding so repeated runs give the same answers.
LLM_TEMPERATURE = 0
LLM_SEED = 0

ATTEMPT_TIMEOUT_S = 20.0
RETRY_BACKOFF_S = (1.0, 4.0)
MAX_ATTEMPTS = len(RETRY_BACKOFF_S) + 1
HTTP_OK = 200
HTTP_TOO_MANY_REQUESTS = 429
HTTP_SERVER_ERRORS = range(500, 600)
HTTP_KEY_REFUSED = (401, 403)

LOCAL_NOT_CONFIGURED = "Local mode is not configured on this machine."
NVIDIA_NOT_CONFIGURED = "Cloud mode is not configured: set NVIDIA_API_KEY."
OPENAI_COMPATIBLE_NOT_CONFIGURED = (
    "Cloud mode is not configured: set SF_LLM_BASE_URL and SF_LLM_API_KEY."
)
UNKNOWN_PROVIDER = (
    "Cloud mode is not configured: set SF_LLM_PROVIDER to nvidia, openai_compatible or stub."
)
CLEAR_TEXT_KEY = (
    "LLM request refused: SF_LLM_API_KEY is sent only over https or to this machine; "
    "check SF_LLM_BASE_URL."
)
RATE_LIMITED = "The LLM provider is rate limiting requests (HTTP 429)."
TIMED_OUT = f"The LLM provider did not answer within {ATTEMPT_TIMEOUT_S:g} s."
UNREADABLE_REPLY = "The LLM reply could not be read."
EMPTY_REPLY = "The LLM reply was empty."
DEADLINE_REACHED = "The request ran out of time before the LLM could be asked."
SCHEMA_MISMATCH = "The LLM reply did not match the expected JSON schema."
STUB_EXHAUSTED = "The stub LLM has no scripted reply left."
CANCELLED = "The run was cancelled."
CLIENT_SETUP_FAILED = (
    "LLM request failed: the HTTP client could not be set up ({error}); check HTTPS_PROXY, "
    "HTTP_PROXY, ALL_PROXY, SSL_CERT_FILE and SSL_CERT_DIR."
)

JSON_INSTRUCTION = (
    "Reply with one JSON object and nothing else: no prose and no code fences. "
    "It must match this JSON schema:\n"
)
REPAIR_INSTRUCTION = (
    "Your reply did not match the JSON schema. Problems: {problems}\n"
    "Reply again with only the corrected JSON object."
)

# Test hooks: tests replace these with an httpx.MockTransport, a recording sleep and a fake clock.
_transport: httpx.BaseTransport | None = None
_sleep = time.sleep
_monotonic = time.monotonic


class LLMError(Exception):
    """An LLM call failed; `kind` is one of the ErrorKind values, the message is safe to show."""

    def __init__(self, kind: ErrorKind, message: str) -> None:
        super().__init__(message)
        self.kind: ErrorKind = kind


class Cancelled(Exception):
    """The caller's `cancelled` event was set: no further LLM request is sent."""


def stop_if_cancelled(cancelled: threading.Event | None) -> None:
    """Raise Cancelled once `cancelled` is set."""
    if cancelled is not None and cancelled.is_set():
        raise Cancelled(CANCELLED)


class _Stop(NamedTuple):
    """When a call stops: at `deadline` (an absolute time.monotonic(), None for no limit) and,
    before its next request, once `cancelled` is set."""

    deadline: float | None
    cancelled: threading.Event | None = None


class StubCall(NamedTuple):
    """One call received by a StubLLM: the tier and the chat messages as they would be sent."""

    tier: str
    messages: list[Message]


class StubLLM:
    """Scripted LLM for SF_LLM_PROVIDER=stub: each call takes the next str reply or LLMError."""

    def __init__(self, replies: Iterable[str | LLMError] = ()) -> None:
        self._replies = deque(replies)
        self.calls: list[StubCall] = []

    def reply(self, tier: str, messages: list[Message]) -> str:
        self.calls.append(StubCall(tier, messages))
        if not self._replies:
            raise LLMError("bad_output", STUB_EXHAUSTED)
        item = self._replies.popleft()
        if isinstance(item, LLMError):
            raise item
        return item


stub = StubLLM()


@dataclass(frozen=True)
class _Endpoint:
    url: httpx.URL
    key: str = field(repr=False)  # "" sends no Authorization header
    key_variable: str
    model: str  # "" lets the endpoint choose its default model
    json_mode: bool  # the provider documents response_format {"type": "json_object"}
    no_thinking: bool = False  # the model must be asked not to think before it answers


def complete_text(
    system: str,
    user: str,
    *,
    tier: Tier = "fast",
    mode: Mode = "cloud",
    max_tokens: int = DEFAULT_MAX_TOKENS,
    deadline: float | None = None,
) -> str:
    """Return the model's reply to one system + user message pair."""
    backend, messages = _backend(mode, tier), _messages(system, user)
    return _complete(backend, tier, messages, max_tokens, _Stop(deadline), json_mode=False)


def complete_json[T: BaseModel](
    system: str,
    user: str,
    schema: type[T],
    *,
    tier: Tier = "fast",
    mode: Mode = "cloud",
    deadline: float | None = None,
    cancelled: threading.Event | None = None,
) -> T:
    """Return the model's reply validated as `schema`, after at most one repair request.

    Once `cancelled` is set, no further request (a retry, a resend or the repair) is sent and
    Cancelled is raised; a request already sent is not stopped.
    """
    backend = _backend(mode, tier)
    instruction = JSON_INSTRUCTION + json.dumps(schema.model_json_schema())
    messages = _messages(f"{system}\n\n{instruction}", user)
    stop, refused = _Stop(deadline, cancelled), None
    for _ in range(JSON_ROUNDS):
        reply = _complete(
            backend, tier, messages, DEFAULT_MAX_TOKENS, stop, json_mode=True, refused=refused
        )
        try:
            return schema.model_validate_json(reply)
        except ValidationError as error:
            repair = REPAIR_INSTRUCTION.format(problems=_problems(error))
        messages = [
            *messages,
            {"role": "assistant", "content": reply},
            {"role": "user", "content": repair},
        ]
        refused = LLMError("bad_output", SCHEMA_MISMATCH)  # no time left for the repair
    raise LLMError("bad_output", SCHEMA_MISMATCH)


def ensure_configured(mode: Mode = "cloud") -> None:
    """Raise the LLMError the first call in `mode` would raise before any request; send nothing."""
    _backend(mode, "fast")


def _env(name: str) -> str:
    return os.environ.get(name, "")


def _chat_url(base: str, path: str, variable: str) -> httpx.URL:
    """`path` joined to the base URL's path (dot segments resolved), its query kept after it.

    Userinfo in the URL is dropped and never sent: SF_LLM_API_KEY is the only credential.
    """
    try:
        url = httpx.URL(base)
    except (httpx.InvalidURL, UnicodeError):  # a lone surrogate cannot be percent-encoded
        raise _invalid_url(variable) from None
    if url.scheme not in ("http", "https") or not url.host:
        raise _invalid_url(variable)
    base_path, mark, query = url.raw_path.partition(b"?")
    joined = base_path.removesuffix(b"/") + b"/" + path.encode("ascii") + mark + query
    return url.copy_with(userinfo=b"", raw_path=joined)


def _messages(system: str, user: str) -> list[Message]:
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _backend(mode: Mode, tier: Tier) -> _Endpoint | StubLLM:
    if mode == "local":
        return _local_endpoint()
    provider = _env("SF_LLM_PROVIDER") or "nvidia"
    if provider == "stub":
        return stub
    model = _env(TIER_MODEL_VARIABLES[tier])
    if provider == "nvidia":
        key = _env("NVIDIA_API_KEY")
        if not key:
            raise LLMError("not_configured", NVIDIA_NOT_CONFIGURED)
        url = _chat_url(NVIDIA_BASE_URL, CHAT_PATH, "")
        resolved = model or DEFAULT_MODELS[tier]
        no_thinking = resolved in NO_THINKING_MODELS
        return _Endpoint(url, key, "NVIDIA_API_KEY", resolved, False, no_thinking)
    if provider == "openai_compatible":
        base = _env("SF_LLM_BASE_URL")
        if not base:
            raise LLMError("not_configured", OPENAI_COMPATIBLE_NOT_CONFIGURED)
        key = _env("SF_LLM_API_KEY")
        url = _chat_url(base, CHAT_PATH, "SF_LLM_BASE_URL")
        if key and url.scheme == "http" and not _is_loopback(url.host):
            raise LLMError("http", CLEAR_TEXT_KEY)  # the key would cross the network in clear text
        return _Endpoint(url, key, "SF_LLM_API_KEY", model, False)
    raise LLMError("not_configured", UNKNOWN_PROVIDER)


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _invalid_url(variable: str) -> LLMError:
    return LLMError("http", f"LLM request failed: {variable} is not a valid http or https URL.")


def _local_endpoint() -> _Endpoint:
    model = _env("SF_LLM_LOCAL_MODEL")
    if not model:
        raise LLMError("not_configured", LOCAL_NOT_CONFIGURED)
    host = _env("OLLAMA_HOST") or OLLAMA_DEFAULT_HOST
    url = _chat_url(host, OLLAMA_CHAT_PATH, "OLLAMA_HOST")
    return _Endpoint(url, "", "", model, True)


def _complete(
    backend: _Endpoint | StubLLM,
    tier: Tier,
    messages: list[Message],
    max_tokens: int,
    stop: _Stop,
    *,
    json_mode: bool,
    refused: LLMError | None = None,
) -> str:
    if isinstance(backend, StubLLM):  # it ignores the deadline, never the cancel
        stop_if_cancelled(stop.cancelled)
        return backend.reply(tier, messages)
    for resend in (False, True):
        tokens = min(2 * max_tokens, MAX_RESEND_TOKENS) if resend else max_tokens
        body = _payload(backend, messages, tokens, json_mode)
        first = refused or LLMError("timeout", DEADLINE_REACHED)  # no time for the first attempt
        error = LLMError("bad_output", EMPTY_REPLY) if resend else first
        content = _read_content(_send(backend, body, stop, error))
        if content is not None and content.strip():
            return content
    raise LLMError("bad_output", EMPTY_REPLY)


def _payload(endpoint: _Endpoint, messages: list[Message], tokens: int, json_mode: bool) -> bytes:
    payload: dict[str, object] = {
        "messages": messages,
        "max_tokens": tokens,
        "temperature": LLM_TEMPERATURE,
        "seed": LLM_SEED,
    }
    if endpoint.model:
        payload["model"] = endpoint.model
    if json_mode and endpoint.json_mode:
        payload["response_format"] = {"type": "json_object"}
    if endpoint.no_thinking:
        payload["chat_template_kwargs"] = {"enable_thinking": False}
    # ASCII escapes keep every character sendable, lone surrogates included.
    return json.dumps(payload).encode("ascii")


def _time_left(deadline: float | None, backoff: float) -> bool:
    """True when a wait of `backoff` plus one full attempt fits before `deadline`."""
    return deadline is None or deadline - _monotonic() >= backoff + ATTEMPT_TIMEOUT_S


def _send(endpoint: _Endpoint, body: bytes, stop: _Stop, refused: LLMError) -> bytes:
    """POST up to MAX_ATTEMPTS times, retrying 429, 5xx and timeouts, while the deadline allows;
    each attempt starts only while the call is not cancelled."""
    failure: LLMError | None = None
    for attempt in range(MAX_ATTEMPTS):
        backoff = RETRY_BACKOFF_S[attempt - 1] if attempt else 0.0
        if not _time_left(stop.deadline, backoff):
            raise failure or refused
        if attempt:
            _sleep(backoff)
        stop_if_cancelled(stop.cancelled)
        try:
            status, reply = _attempt(endpoint, body)
        except LLMError as error:
            if error.kind != "timeout":
                raise
            failure = error
            continue
        if status == HTTP_OK:
            return reply
        failure = _status_error(status, endpoint)
        if status != HTTP_TOO_MANY_REQUESTS and status not in HTTP_SERVER_ERRORS:
            raise failure
    raise failure or refused


def _attempt(endpoint: _Endpoint, body: bytes) -> tuple[int, bytes]:
    """One request, connect to last body byte, limited to ATTEMPT_TIMEOUT_S (worker thread)."""
    started = _monotonic()
    client = _build_client(endpoint)
    worker = ThreadPoolExecutor(max_workers=1)
    try:
        future = worker.submit(_exchange, client, endpoint, body)
        status, reply = future.result(timeout=ATTEMPT_TIMEOUT_S)
    except (FutureTimeout, httpx.TimeoutException):
        raise LLMError("timeout", TIMED_OUT) from None
    except UnicodeEncodeError:
        message = f"LLM request failed: {endpoint.key_variable} must hold ASCII characters only."
        raise LLMError("http", message) from None
    except (httpx.HTTPError, OSError) as error:
        message = f"Could not reach the LLM provider ({type(error).__name__})."
        raise LLMError("http", message) from None
    finally:
        client.close()
        worker.shutdown(wait=False)
    if _monotonic() - started > ATTEMPT_TIMEOUT_S:
        raise LLMError("timeout", TIMED_OUT)
    return status, reply


def _build_client(endpoint: _Endpoint) -> httpx.Client:
    """HTTP client that never uses a proxy for a loopback host; failures name variables only."""
    mounts = {"http://": None, "https://": None} if _is_loopback(endpoint.url.host) else None
    try:
        return httpx.Client(transport=_transport, timeout=ATTEMPT_TIMEOUT_S, mounts=mounts)
    except Exception as error:  # ImportError (SOCKS), ValueError or InvalidURL (proxy), OSError
        message = CLIENT_SETUP_FAILED.format(error=type(error).__name__)
        raise LLMError("http", message) from None


def _exchange(client: httpx.Client, endpoint: _Endpoint, body: bytes) -> tuple[int, bytes]:
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if endpoint.key:
        headers["Authorization"] = f"Bearer {endpoint.key}"
    with client.stream("POST", endpoint.url, content=body, headers=headers) as response:
        # Only a 200 body is used; an error body is never read, so it is never held or shown.
        reply = response.read() if response.status_code == HTTP_OK else b""
        return response.status_code, reply


def _status_error(status: int, endpoint: _Endpoint) -> LLMError:
    if status == HTTP_TOO_MANY_REQUESTS:
        return LLMError("rate_limited", RATE_LIMITED)
    if status in HTTP_KEY_REFUSED and endpoint.key_variable:
        return LLMError(
            "http", f"LLM request was refused with HTTP {status}: check {endpoint.key_variable}."
        )
    return LLMError("http", f"LLM request failed with HTTP {status}.")


def _read_content(reply: bytes) -> str | None:
    try:
        content = json.loads(reply)["choices"][0]["message"]["content"]
    except (ValueError, LookupError, TypeError, RecursionError):
        raise LLMError("bad_output", UNREADABLE_REPLY) from None
    if content is not None and not isinstance(content, str):
        raise LLMError("bad_output", UNREADABLE_REPLY)
    return content


def _problems(error: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(part) for part in item['loc']) or 'reply'}: {item['msg']}"
        for item in error.errors(include_url=False)
    )
