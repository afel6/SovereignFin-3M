"""HTTP client for the question-answering API; every failure becomes a friendly line."""

import asyncio
import os
import re
from dataclasses import dataclass
from time import monotonic
from typing import Any, Literal

import httpx
import pydantic

from orchestrator.api_contract import AskRequest, AskResponse, ErrorDetail, HealthResponse, Mode

API_BASE_VARIABLE = "SF_API_BASE"
DEFAULT_API_BASE = "http://127.0.0.1:8000"
ASK_TIMEOUT_S = 95.0
HEALTH_TIMEOUT_S = 15.0
CONNECT_TIMEOUT_S = 5.0
ASK_PATH = "/ask"
HEALTH_PATH = "/health"
OPENAPI_PATH = "/openapi.json"
MOCK_API_TITLE = "SovereignFin-3M mock API"
LIVE_API_TITLE = "SovereignFin-3M API"
RETRY_AFTER_HEADER = "Retry-After"
RETRY_AFTER_PATTERN = re.compile(r"[0-9]+")

HTTP_OK = 200
HTTP_PAYLOAD_TOO_LARGE = 413
HTTP_UNPROCESSABLE = 422
HTTP_INTERNAL_ERROR = 500
HTTP_UNAVAILABLE = 503

UNREACHABLE = "Cannot reach the API server. Check that it is running, then try again."
TIMED_OUT = "The server took too long to answer. Try again."
BAD_ADDRESS = "SF_API_BASE is not a valid http or https address."
UNREADABLE = "The server sent a reply this page cannot read."
TOO_LARGE = "The question is too large to send. Shorten it and try again."
INVALID = "The server did not accept the question. Use 1 to 2000 characters."
INTERNAL = "The server hit an internal error. Try again."
UNAVAILABLE = "The service is unavailable right now. Try again later."
UNEXPECTED_STATUS = "The server answered with an unexpected status (HTTP {status})."
EMPTY_QUESTION = "Type a question first."
LONG_QUESTION = "Shorten the question to 2000 characters or fewer."

TOO_LONG_ERROR_TYPE = "string_too_long"
_FIXED_STATUS_LINES = {
    HTTP_PAYLOAD_TOO_LARGE: TOO_LARGE,
    HTTP_UNPROCESSABLE: INVALID,
    HTTP_INTERNAL_ERROR: INTERNAL,
}


ServerKind = Literal["mock", "live", "unknown"]


@dataclass(frozen=True)
class Failure:
    """One friendly line shown to the user."""

    message: str


def api_base() -> str:
    """The API address from the environment, read on every call."""
    return os.environ.get(API_BASE_VARIABLE) or DEFAULT_API_BASE


def make_client() -> httpx.AsyncClient:
    """A new async HTTP client that ignores proxy environment settings."""
    return httpx.AsyncClient(trust_env=False)


def question_problem(question: str) -> str | None:
    """The friendly line for a question the server would refuse, or None when it is valid."""
    try:
        AskRequest(question=question)
    except pydantic.ValidationError as error:
        if any(item["type"] == TOO_LONG_ERROR_TYPE for item in error.errors()):
            return LONG_QUESTION
        return EMPTY_QUESTION
    return None


def _url(base: str, path: str) -> str:
    """The request address: the base without its trailing slashes, then the path."""
    return base.rstrip("/") + path


async def _send(
    client: httpx.AsyncClient, method: str, url: str, limit: float, **kwargs: Any
) -> httpx.Response | Failure:
    """Send one request; the timer covers the whole call including the body read."""
    started = monotonic()
    timeout = httpx.Timeout(limit, connect=CONNECT_TIMEOUT_S)
    try:
        async with asyncio.timeout(limit):
            response = await client.request(method, url, timeout=timeout, **kwargs)
    except (TimeoutError, httpx.TimeoutException):
        return Failure(TIMED_OUT)
    except (httpx.InvalidURL, httpx.UnsupportedProtocol):
        return Failure(BAD_ADDRESS)
    except httpx.TransportError:
        return Failure(UNREACHABLE)
    except httpx.HTTPError:
        return Failure(UNREADABLE)
    if monotonic() - started > limit:
        return Failure(TIMED_OUT)
    return response


def _retry_suffix(response: httpx.Response) -> str:
    """The wait hint from a Retry-After header made only of digits, else an empty string."""
    value = response.headers.get(RETRY_AFTER_HEADER, "")
    if not RETRY_AFTER_PATTERN.fullmatch(value):
        return ""
    seconds = value.lstrip("0") or "0"
    unit = "second" if seconds == "1" else "seconds"
    return f" (try again in {seconds} {unit})"


def _unavailable(response: httpx.Response) -> Failure:
    try:
        detail = ErrorDetail.model_validate_json(response.content).detail
    except pydantic.ValidationError:
        detail = UNAVAILABLE
    return Failure(detail + _retry_suffix(response))


async def ask(
    client: httpx.AsyncClient, base: str, question: str, mode: Mode, thread_id: str | None
) -> AskResponse | Failure:
    """Ask one question; the question is sent exactly as typed."""
    body = {"question": question, "mode": mode, "thread_id": thread_id}
    limit = ASK_TIMEOUT_S
    result = await _send(client, "POST", _url(base, ASK_PATH), limit, json=body)
    if isinstance(result, Failure):
        return result
    if result.status_code == HTTP_OK:
        try:
            return AskResponse.model_validate_json(result.content)
        except pydantic.ValidationError:
            return Failure(UNREADABLE)
    if result.status_code == HTTP_UNAVAILABLE:
        return _unavailable(result)
    line = _FIXED_STATUS_LINES.get(result.status_code)
    return Failure(line or UNEXPECTED_STATUS.format(status=result.status_code))


async def health(client: httpx.AsyncClient, base: str) -> HealthResponse | Failure:
    """Fetch the service status."""
    limit = HEALTH_TIMEOUT_S
    result = await _send(client, "GET", _url(base, HEALTH_PATH), limit)
    if isinstance(result, Failure):
        return result
    if result.status_code != HTTP_OK:
        return Failure(UNEXPECTED_STATUS.format(status=result.status_code))
    try:
        return HealthResponse.model_validate_json(result.content)
    except pydantic.ValidationError:
        return Failure(UNREADABLE)


def _title_kind(title: object) -> ServerKind:
    if title == MOCK_API_TITLE:
        return "mock"
    if title == LIVE_API_TITLE:
        return "live"
    return "unknown"


async def server_kind(client: httpx.AsyncClient, base: str) -> ServerKind:
    """Tell the mock server from the live one by its API title; never raises."""
    result = await _send(client, "GET", _url(base, OPENAPI_PATH), HEALTH_TIMEOUT_S)
    if isinstance(result, Failure) or result.status_code != HTTP_OK:
        return "unknown"
    try:
        title = result.json()["info"]["title"]
    except (ValueError, KeyError, TypeError):
        return "unknown"
    return _title_kind(title)
