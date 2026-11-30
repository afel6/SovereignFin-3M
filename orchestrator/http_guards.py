"""Request guards shared by the API and the mock: the body cap of POST /ask and POST
/ask/stream, and 422 bodies that echo nothing.

Imports only the standard library, FastAPI and Starlette, so the mock runs with the api group.
"""

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

ASK_PATH = "/ask"
ASK_STREAM_PATH = "/ask/stream"
CAPPED_PATHS = frozenset({ASK_PATH, ASK_STREAM_PATH})
MAX_BODY_BYTES = 32 * 1024
BODY_TOO_LARGE = "Request body too large"
ECHOED_ERROR_KEYS = ("input", "ctx")
BODY_NOT_PARSED = "There was an error parsing the body"  # json.loads error other than bad syntax
UNPARSABLE_BODY = {"type": "json_invalid", "loc": ["body", 0], "msg": "JSON decode error"}


def add_request_guards(app: FastAPI) -> None:
    """Install the 422 handlers and the body cap; call it before adding CORS, so a 413 carries
    the CORS headers."""
    app.add_exception_handler(RequestValidationError, _invalid_body)
    app.add_exception_handler(400, _unparsable_body)
    app.add_middleware(_AskBodyLimit)


async def _invalid_body(request: Request, exc: RequestValidationError) -> JSONResponse:
    """FastAPI's 422 error list without the input and context it would echo."""
    detail = [{k: v for k, v in e.items() if k not in ECHOED_ERROR_KEYS} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": jsonable_encoder(detail)})


async def _unparsable_body(request: Request, exc: HTTPException) -> Response:
    """A body json.loads cannot read (not UTF-8, a huge integer, deep nesting) is a 422 as well."""
    if exc.detail == BODY_NOT_PARSED:
        return JSONResponse(status_code=422, content={"detail": [UNPARSABLE_BODY]})
    return await http_exception_handler(request, exc)


class _AskBodyLimit:
    """Answer 413 to a POST body over MAX_BODY_BYTES on CAPPED_PATHS before the app reads any of
    it."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] != "POST"
            or scope["path"] not in CAPPED_PATHS
        ):
            await self.app(scope, receive, send)
            return
        messages = None if _declares_too_much(scope) else await _read_capped(receive)
        if messages is None:
            too_large = JSONResponse(status_code=413, content={"detail": BODY_TOO_LARGE})
            await too_large(scope, receive, send)
            return
        await self.app(scope, _replay(messages, receive), send)


def _declares_too_much(scope: Scope) -> bool:
    """True when a Content-Length header is over MAX_BODY_BYTES."""
    for name, value in scope["headers"]:
        digits = value.lstrip(b"0")
        if name == b"content-length" and digits.isdigit():
            if len(digits) > len(str(MAX_BODY_BYTES)) or int(digits) > MAX_BODY_BYTES:
                return True
    return False


async def _read_capped(receive: Receive) -> list[Message] | None:
    """The body messages in order, or None as soon as their bytes pass MAX_BODY_BYTES."""
    messages: list[Message] = []
    size = 0
    while True:
        message = await receive()
        messages.append(message)
        if message["type"] != "http.request":  # the client went away; the app sees that
            return messages
        size += len(message.get("body", b""))
        if size > MAX_BODY_BYTES:
            return None
        if not message.get("more_body", False):
            return messages


def _replay(messages: list[Message], receive: Receive) -> Receive:
    """A receive that gives the messages already read, then the client's own."""
    pending = iter(messages)

    async def replayed() -> Message:
        message = next(pending, None)
        return message if message is not None else await receive()

    return replayed
