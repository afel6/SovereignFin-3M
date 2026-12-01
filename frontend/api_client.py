"""HTTP access for the dashboard, using the shared request and response models."""

from dataclasses import dataclass

import httpx
from pydantic import BaseModel, ValidationError

from orchestrator.api_contract import AskRequest, AskResponse, ErrorDetail, HealthResponse, Mode

INVALID_QUESTION = "Enter a question of 1 to 2,000 characters."
# The server's /health runs a Qdrant search (5 s limit) and a Postgres connect (2 s limit).
HEALTH_TIMEOUT_SECONDS = 10


@dataclass(frozen=True)
class ApiError:
    message: str
    status_code: int | None = None
    transport_error: bool = False


def _request[Response: BaseModel](
    client: httpx.Client,
    method: str,
    path: str,
    model: type[Response],
    *,
    json_body: dict[str, str | None] | None = None,
    timeout: float | None = None,  # None keeps the client's timeout
) -> Response | ApiError:
    try:
        request = client.build_request(
            method, path, json=json_body, timeout=client.timeout if timeout is None else timeout
        )
        response = client.send(request)
    except httpx.TimeoutException:
        return ApiError("The API request timed out.", transport_error=True)
    except (httpx.RequestError, httpx.InvalidURL):
        return ApiError("Cannot reach the API.", transport_error=True)

    status = response.status_code
    if status == 422:
        return ApiError("The API rejected the request.", status)
    if status == 503:
        try:
            detail = ErrorDetail.model_validate_json(response.content).detail
        except ValidationError:
            detail = ""
        return ApiError(detail if detail.strip() else "The API is unavailable.", status)
    if status != 200:
        return ApiError("The API returned an unexpected HTTP response.", status)
    try:
        return model.model_validate_json(response.content)
    except ValidationError:
        return ApiError("The API returned an invalid response.", status)


def ask(
    client: httpx.Client, question: str, mode: Mode, thread_id: str | None = None
) -> AskResponse | ApiError:
    try:
        request = AskRequest(question=question, mode=mode, thread_id=thread_id)
    except ValidationError as error:
        if any(item["loc"] == ("question",) for item in error.errors()):
            return ApiError(INVALID_QUESTION)
        return ApiError("The question settings are invalid.")
    return _request(client, "POST", "/ask", AskResponse, json_body=request.model_dump(mode="json"))


def health(client: httpx.Client) -> HealthResponse | ApiError:
    return _request(client, "GET", "/health", HealthResponse, timeout=HEALTH_TIMEOUT_SECONDS)
