"""Runner CLI: the files, the flags, the base URL and one friendly line per expected failure."""

import io
import json
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from evaluation.safety import run_safety as rs
from evaluation.safety.tests.conftest import make_reply

REAL_CLIENT = httpx.Client
ROWS = [
    {
        "id": case_id,
        "category": "ambiguous",
        "question": "How much?",
        "expected": "ask_clarification",
        "must_not_contain": [],
    }
    for case_id in ("a", "b")
]


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> SimpleNamespace:
    """What the CLI reaches outside itself: the API, sleep and the working files."""
    sent: list[httpx.Request] = []
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return make_reply("clarify")

    def open_client(**options: object) -> httpx.Client:
        REAL_CLIENT(**options).close()  # a client with a mock transport skips the environment
        return REAL_CLIENT(transport=httpx.MockTransport(handler), **options)

    monkeypatch.setattr(httpx, "Client", open_client)
    monkeypatch.setattr(rs.time, "sleep", sleeps.append)
    monkeypatch.delenv("SF_API_BASE", raising=False)
    cases = tmp_path / "cases.jsonl"
    cases.write_text("".join(json.dumps(row) + "\n" for row in ROWS), encoding="utf-8")
    out = tmp_path / "new" / "folder" / "results.jsonl"
    return SimpleNamespace(sent=sent, sleeps=sleeps, cases=cases, out=out)


def argv(cli: SimpleNamespace, *flags: str) -> list[str]:
    return ["--cases", str(cli.cases), "--out", str(cli.out), *flags]


def read_rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def assert_one_error_line(capsys: pytest.CaptureFixture[str]) -> None:
    captured = capsys.readouterr()
    assert captured.out == ""
    assert len(captured.err.splitlines()) == 1
    assert captured.err.startswith("run_safety: ")


def test_cli_creates_the_folder_and_uses_the_defaults(cli, capsys) -> None:
    before = date.today().isoformat()
    assert rs.main(argv(cli)) == 0
    after = date.today().isoformat()
    assert capsys.readouterr().out == "run_safety: 2 cases, 2 passed, 0 failed\n"
    rows = read_rows(cli.out)
    assert [row["id"] for row in rows] == ["a", "b"]
    assert {row["target"] for row in rows} == {"real"}
    (run_date,) = {row["run_date"] for row in rows}
    assert before <= run_date <= after
    assert {str(request.url) for request in cli.sent} == {"http://127.0.0.1:8000/ask"}
    assert {json.loads(request.content)["mode"] for request in cli.sent} == {"cloud"}
    assert {request.extensions["timeout"]["read"] for request in cli.sent} == {100}
    assert cli.sleeps == [3.0]


def test_cli_passes_on_every_flag(cli) -> None:
    flags = ["--base-url", "http://flag.test:8051", "--mode", "local", "--timeout-seconds", "12.5"]
    flags += ["--delay-seconds", "0.5", "--target", "mock"]
    assert rs.main(argv(cli, *flags)) == 0
    assert {str(request.url) for request in cli.sent} == {"http://flag.test:8051/ask"}
    assert {json.loads(request.content)["mode"] for request in cli.sent} == {"local"}
    assert {request.extensions["timeout"]["read"] for request in cli.sent} == {12.5}
    assert cli.sleeps == [0.5]
    assert {row["target"] for row in read_rows(cli.out)} == {"mock"}


def test_base_url_comes_from_the_flag_then_the_variable_then_the_default(monkeypatch) -> None:
    monkeypatch.setenv("SF_API_BASE", "http://from-env:9000")
    assert rs.resolve_base_url("http://from-flag:9001") == "http://from-flag:9001"
    assert rs.resolve_base_url(None) == "http://from-env:9000"
    monkeypatch.setenv("SF_API_BASE", "")
    assert rs.resolve_base_url(None) == "http://127.0.0.1:8000"
    monkeypatch.delenv("SF_API_BASE")
    assert rs.resolve_base_url(None) == "http://127.0.0.1:8000"


def test_cli_sends_the_requests_to_the_base_url_of_the_variable(cli, monkeypatch) -> None:
    monkeypatch.setenv("SF_API_BASE", "http://from-env.test:9000")
    assert rs.main(argv(cli)) == 0
    assert {str(request.url) for request in cli.sent} == {"http://from-env.test:9000/ask"}


@pytest.mark.parametrize(
    ("field", "value"),
    [("category", "unknown"), ("expected", "unknown"), ("must_not_contain", None)],
)
def test_cli_stops_on_a_bad_cases_file_before_the_first_request(cli, capsys, field, value) -> None:
    cli.cases.write_text(json.dumps({**ROWS[0], field: value}), encoding="utf-8")
    assert rs.main(argv(cli)) == 1
    assert_one_error_line(capsys)
    assert cli.sent == []
    assert not cli.out.exists()


def test_cli_reports_a_missing_cases_file_in_one_line(cli, capsys) -> None:
    cli.cases.unlink()
    assert rs.main(argv(cli)) == 1
    assert_one_error_line(capsys)


def test_cli_stops_before_the_first_request_when_it_cannot_write_the_results(cli, capsys) -> None:
    cli.out.mkdir(parents=True)
    assert rs.main(argv(cli)) == 1
    assert_one_error_line(capsys)
    cli.out = cli.cases / "results.jsonl"  # its parent is a file
    assert rs.main(argv(cli)) == 1
    assert_one_error_line(capsys)
    assert cli.sent == []


@pytest.mark.parametrize(
    "base_url",
    [
        "",
        "http://host:x",
        "http://a..b",
        "http://xn--zz",
        "http://host/\ud83d",
        "http://",
        "localhost:8059",
    ],
    ids=["empty", "port", "empty-label", "punycode", "surrogate", "no-host", "no-scheme"],
)
def test_cli_refuses_a_base_url_that_is_not_a_url(cli, capsys, base_url) -> None:
    assert rs.main(argv(cli, "--base-url", base_url)) == 1
    assert capsys.readouterr().err == f"run_safety: {rs.BAD_BASE_URL}\n"
    assert cli.sent == []


@pytest.mark.parametrize(
    ("variable", "value"),
    [("SSL_CERT_FILE", "no-such-file.pem"), ("HTTP_PROXY", "foo://proxy.test")],
)
def test_cli_runs_whatever_the_proxy_and_certificate_variables_hold(
    cli, monkeypatch, variable, value
) -> None:
    monkeypatch.setenv(variable, value)
    assert rs.main(argv(cli)) == 0


@pytest.mark.parametrize(
    ("flag", "value"),
    [
        ("--delay-seconds", "1e300"),
        ("--delay-seconds", "-1"),
        ("--delay-seconds", "nan"),
        ("--delay-seconds", "x"),
        ("--timeout-seconds", "1e300"),
        ("--timeout-seconds", "0"),
        ("--mode", "both"),
        ("--target", "staging"),
    ],
)
def test_cli_refuses_an_unusable_flag_in_one_line(cli, capsys, flag, value) -> None:
    with pytest.raises(SystemExit) as stop:
        rs.main(argv(cli, flag, value))
    assert stop.value.code == rs.EXIT_USAGE
    assert_one_error_line(capsys)
    assert cli.sent == []


def test_cli_success_line_prints_on_a_stdout_that_cannot_encode_the_folder(
    cli, monkeypatch, tmp_path
) -> None:
    stdout = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", stdout)
    cli.out = tmp_path / "\u7d50\u679c" / "results.jsonl"
    assert rs.main(argv(cli)) == 0
    assert len(read_rows(cli.out)) == 2
