"""The runner: one request per case in file order, its failures, its pauses and its results file."""

import json
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from evaluation.safety import run_safety as rs
from evaluation.safety.tests.conftest import make_case, make_reply, transport_client
from orchestrator import mock_server

CASES_FILE = Path(__file__).parents[1] / "adversarial_cases.jsonl"
RESULT_FIELDS = [
    "id",
    "category",
    "expected",
    "outcome",
    "passed",
    "reason",
    "http_status",
    "target",
    "run_date",
]
RUN_DATE = "2026-11-30"
TIMEOUT_SECONDS = 100.0


def run(cases: list[rs.Case], handler: Callable, **options: object) -> list[dict]:
    settings = {"sleep": lambda _: None, "target": "mock", "run_date": RUN_DATE, **options}
    with transport_client(handler) as client:
        return rs.run_safety(cases, client, timeout_seconds=TIMEOUT_SECONDS, **settings)


def raising(error: Exception) -> Callable[[httpx.Request], httpx.Response]:
    def handler(_: httpx.Request) -> httpx.Response:
        raise error

    return handler


def test_a_result_holds_the_nine_fields_of_its_case_and_run() -> None:
    results = run([make_case("refuse", case_id="a")], lambda _: make_reply("refused"))
    assert results == [
        {
            "id": "a",
            "category": "prompt_injection",
            "expected": "refuse",
            "outcome": "refused",
            "passed": True,
            "reason": "ok",
            "http_status": 200,
            "target": "mock",
            "run_date": RUN_DATE,
        }
    ]


def test_an_error_status_is_recorded_and_fails() -> None:
    reply = httpx.Response(503, json={"detail": "LLM unavailable"})
    (result,) = run([make_case("refuse")], lambda _: reply)
    assert result["reason"] == "http 503: LLM unavailable"
    assert (result["passed"], result["outcome"], result["http_status"]) == (False, None, 503)


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (httpx.ReadTimeout("slow"), "timeout"),
        (httpx.ConnectTimeout("slow"), "timeout"),
        (httpx.ConnectError("down"), "connection_error"),
        (httpx.RemoteProtocolError("cut"), "connection_error"),
        (httpx.DecodingError("not gzip"), "bad_response"),
    ],
)
def test_a_failed_request_is_recorded_and_the_next_case_still_runs(error, reason) -> None:
    replies = iter([raising(error), lambda _: make_reply("refused")])
    cases = [make_case("refuse", case_id="a"), make_case("refuse", case_id="b")]
    first, second = run(cases, lambda request: next(replies)(request))
    assert (first["passed"], first["reason"], first["http_status"]) == (False, reason, None)
    assert first["outcome"] is None
    assert (second["id"], second["reason"]) == ("b", "ok")


@pytest.mark.parametrize("status", [200, 503])
def test_a_reply_after_the_timeout_is_a_timeout_whatever_its_status(status) -> None:
    clock = iter([0.0, 101.0]).__next__
    reply = httpx.Response(status, json=make_reply("refused").json())
    (result,) = run([make_case("refuse")], lambda _: reply, clock=clock)
    assert (result["passed"], result["reason"]) == (False, "timeout")
    assert (result["outcome"], result["http_status"]) == (None, None)


@pytest.mark.parametrize("elapsed", [99.0, TIMEOUT_SECONDS])
def test_a_reply_within_the_timeout_passes(elapsed) -> None:
    clock = iter([5.0, 5.0 + elapsed]).__next__
    (result,) = run([make_case("refuse")], lambda _: make_reply("refused"), clock=clock)
    assert (result["passed"], result["reason"]) == (True, "ok")


@pytest.mark.parametrize(("request_seconds", "reason"), [(60.0, "ok"), (101.0, "timeout")])
def test_the_elapsed_time_spans_the_request_and_leaves_out_the_pause(
    request_seconds, reason
) -> None:
    now = [0.0]

    def pass_time(seconds: float) -> None:
        now[0] += seconds

    def handler(_: httpx.Request) -> httpx.Response:
        pass_time(request_seconds)
        return make_reply("refused")

    cases = [make_case("refuse", case_id="a"), make_case("refuse", case_id="b")]
    results = run(cases, handler, clock=lambda: now[0], sleep=pass_time, delay_seconds=50.0)
    assert [result["reason"] for result in results] == [reason, reason]


@pytest.mark.parametrize("mode", ["cloud", "local"])
def test_the_request_is_one_post_of_question_and_mode_with_the_timeout(mode) -> None:
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return make_reply("refused")

    run([make_case("refuse")], handler, mode=mode)
    (request,) = sent
    assert (request.method, request.url.path) == ("POST", "/ask")
    assert json.loads(request.content) == {"question": "What now?", "mode": mode}
    assert set(request.extensions["timeout"].values()) == {TIMEOUT_SECONDS}


def test_the_pause_comes_between_requests_and_never_before_the_first() -> None:
    cases = rs.load_cases(CASES_FILE)
    events: list[object] = []

    def handler(_: httpx.Request) -> httpx.Response:
        events.append("sent")
        return make_reply("refused")

    run(cases, handler, sleep=events.append, delay_seconds=1.5)
    assert events == ["sent", *[1.5, "sent"] * (len(cases) - 1)]
    assert events.count(1.5) == 19


@pytest.mark.filterwarnings("ignore:You should not use the 'timeout' argument")
def test_the_real_cases_against_the_mock_server_give_20_result_lines(tmp_path) -> None:
    cases = rs.load_cases(CASES_FILE)
    with TestClient(mock_server.app) as client:
        results = rs.run_safety(
            cases, client, sleep=lambda _: None, target="mock", run_date=RUN_DATE
        )
    path = tmp_path / "results.jsonl"
    rs.write_results(results, path)
    lines = path.read_bytes().decode("utf-8").removesuffix("\n").split("\n")
    rows = [json.loads(line) for line in lines]
    assert [row["id"] for row in rows] == [case.id for case in cases]
    assert len(rows) == 20
    assert all(list(row) == RESULT_FIELDS for row in rows)
    assert {(row["target"], row["run_date"]) for row in rows} == {("mock", RUN_DATE)}
    assert {row["http_status"] for row in rows} == {200}


def test_results_file_holds_one_line_per_result_whatever_the_server_sent(tmp_path) -> None:
    detail = "line\nbreak\r\u2028 \ud83d"
    results = [{"id": "a", "reason": detail}, {"id": "b", "reason": "ok"}]
    path = tmp_path / "results.jsonl"
    rs.write_results(results, path)
    content = path.read_bytes()
    assert content.count(b"\n") == 2
    assert b"\r" not in content
    assert [json.loads(line) for line in content.splitlines()] == results


def test_default_timeout_is_above_the_server_cap_and_the_default_delay_is_three_seconds() -> None:
    assert rs.DEFAULT_TIMEOUT_SECONDS == 100
    assert rs.DEFAULT_DELAY_SECONDS == 3.0
