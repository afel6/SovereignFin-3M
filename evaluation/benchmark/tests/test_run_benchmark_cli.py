"""Benchmark CLI: one friendly line per expected failure, the flags and the environment."""

import csv
import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from evaluation.benchmark import run_benchmark as rb
from evaluation.benchmark.tests.conftest import (
    FIXED_SENTENCE,
    QUESTION_ROWS,
    Recorder,
    assert_outputs_written,
    read_results,
)
from orchestrator import llm

REAL_CLIENT = httpx.Client


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """What the CLI reaches outside itself: the API, the search module, the stub LLM and sleep."""
    recorder, stub = Recorder(), llm.StubLLM([FIXED_SENTENCE] * 3)
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={"answer": "ok"})

    def open_client(**options: object) -> httpx.Client:
        REAL_CLIENT(**options).close()  # a client with a mock transport skips the environment
        return REAL_CLIENT(transport=httpx.MockTransport(handler), **options)

    monkeypatch.setitem(sys.modules, "fake_search", SimpleNamespace(search=recorder.search))
    monkeypatch.setattr(llm, "stub", stub)
    monkeypatch.setattr(httpx, "Client", open_client)
    monkeypatch.setattr(rb.time, "sleep", recorder.sleep)
    monkeypatch.delenv("SF_API_BASE", raising=False)
    return SimpleNamespace(recorder=recorder, stub=stub, sent=sent)


def arguments(questions: Path, out_dir: Path, *flags: str) -> list[str]:
    required = ["--questions", str(questions), "--out-dir", str(out_dir)]
    return [*required, "--baseline-search", "fake_search:search", *flags]


def test_cli_rejects_a_baseline_search_without_a_colon(questions, tmp_path, capsys) -> None:
    argv = ["--questions", str(questions), "--out-dir", str(tmp_path / "out")]
    assert rb.main([*argv, "--baseline-search", "nocolon"]) == 1
    captured = capsys.readouterr()
    assert len((captured.out + captured.err).strip().splitlines()) == 1
    assert not (tmp_path / "out").exists()


def test_cli_rejects_a_function_that_cannot_be_imported(questions, tmp_path, capsys) -> None:
    argv = ["--questions", str(questions), "--out-dir", str(tmp_path / "out")]
    assert rb.main([*argv, "--baseline-search", "json:no_such_function"]) == 1
    captured = capsys.readouterr()
    assert len((captured.out + captured.err).strip().splitlines()) == 1


def test_cli_reports_a_missing_questions_file_in_one_line(tmp_path, capsys) -> None:
    argv = ["--questions", str(tmp_path / "missing.csv"), "--out-dir", str(tmp_path / "out")]
    assert rb.main([*argv, "--baseline-search", "json:dumps"]) == 1
    captured = capsys.readouterr()
    assert len((captured.out + captured.err).strip().splitlines()) == 1


@pytest.mark.parametrize(
    "lines",
    [
        ["id,category,question", "q1,text,Why?"],
        [",".join(QUESTION_ROWS[0]), "q1,text"],
        [",".join(QUESTION_ROWS[0]), "q1,numeric,How much?,About ten.,ten,AAPL,0001-a"],
        [",".join(QUESTION_ROWS[0]), "q1,numeric,How much?,About ten.,nan,AAPL,0001-a"],
        [",".join(QUESTION_ROWS[0]), "q1,opinion,Why?,Because.,,,x"],
        [",".join(QUESTION_ROWS[0])],
        [",".join(QUESTION_ROWS[0]), f"q1,text,{'x' * (csv.field_size_limit() + 1)},Yes.,,,x"],
    ],
    ids=[
        "missing-column",
        "short-row",
        "bad-gold-number",
        "nan-gold-number",
        "unknown-category",
        "no-rows",
        "field-over-the-csv-limit",
    ],
)
def test_cli_reports_an_unusable_questions_file_in_one_line(tmp_path, capsys, lines) -> None:
    path = tmp_path / "questions.csv"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    argv = ["--questions", str(path), "--out-dir", str(tmp_path / "out")]
    assert rb.main([*argv, "--baseline-search", "json:dumps"]) == 1
    captured = capsys.readouterr()
    assert len((captured.out + captured.err).strip().splitlines()) == 1
    assert not (tmp_path / "out").exists()


def test_cli_wires_the_llm_client_the_defaults_and_the_base_url(
    cli, questions, tmp_path, capsys
) -> None:
    out_dir = tmp_path / "new" / "out"
    assert rb.main(arguments(questions, out_dir, "--base-url", "http://bench.test")) == 0
    assert len(capsys.readouterr().out.strip().splitlines()) == 1
    assert {request.url.host for request in cli.sent} == {"bench.test"}
    assert {request.extensions["timeout"]["read"] for request in cli.sent} == {100}
    assert cli.recorder.sleeps == [rb.DEFAULT_DELAY_SECONDS] * 5
    assert [call.tier for call in cli.stub.calls] == ["strong"] * 3
    assert {r["answer"] for r in read_results(out_dir)} == {"ok", FIXED_SENTENCE}
    assert "- Target: real system" in (out_dir / "comparison.md").read_text(encoding="utf-8")


def test_cli_passes_on_the_delay_the_timeout_the_target_and_the_address_variable(
    cli, questions, tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("SF_API_BASE", "http://from-env.test")
    flags = ["--delay-seconds", "1.5", "--timeout-seconds", "12.5", "--target", "mock"]
    assert rb.main(arguments(questions, tmp_path / "out", *flags)) == 0
    assert {request.url.host for request in cli.sent} == {"from-env.test"}
    assert {request.extensions["timeout"]["read"] for request in cli.sent} == {12.5}
    assert cli.recorder.sleeps == [1.5] * 5
    text = (tmp_path / "out" / "comparison.md").read_text(encoding="utf-8")
    assert "- Target: mock server" in text


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("SSL_CERT_FILE", "no-such-file.pem"),
        ("HTTP_PROXY", "foo://proxy.test"),
        ("HTTP_PROXY", "http://proxy.test:x"),
    ],
)
def test_cli_runs_whatever_the_proxy_and_certificate_variables_hold(
    cli, questions, tmp_path, monkeypatch, variable, value
) -> None:
    monkeypatch.setenv(variable, value)
    assert rb.main(arguments(questions, tmp_path / "out")) == 0
    assert_outputs_written(tmp_path / "out")


@pytest.mark.parametrize(
    ("flag", "value"),
    [
        ("--delay-seconds", "1e300"),
        ("--delay-seconds", "-1"),
        ("--timeout-seconds", "1e300"),
        ("--timeout-seconds", "0"),
    ],
)
def test_cli_refuses_seconds_the_clock_cannot_hold_in_one_line(
    cli, questions, tmp_path, capsys, flag, value
) -> None:
    with pytest.raises(SystemExit) as stop:
        rb.main(arguments(questions, tmp_path / "out", flag, value))
    assert stop.value.code == rb.EXIT_USAGE
    assert len(capsys.readouterr().err.strip().splitlines()) == 1
    assert cli.sent == []


def test_cli_success_line_prints_on_a_stdout_that_cannot_encode_the_folder(
    cli, questions, tmp_path, monkeypatch
) -> None:
    stdout = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", stdout)
    assert rb.main(arguments(questions, tmp_path / "\u7d50\u679c")) == 0
    stdout.flush()
    assert len(stdout.buffer.getvalue().splitlines()) == 1


@pytest.mark.parametrize(
    "base_url",
    [
        "http://host:x",
        "http://a..b",
        "http://host/\ud83d",
        "http://",
        "localhost:8059",
    ],
    ids=["bad-port", "empty-label", "lone-surrogate", "no-host", "no-scheme"],
)
def test_cli_rejects_a_base_url_that_is_not_a_url(
    cli, questions, tmp_path, capsys, base_url
) -> None:
    assert rb.main(arguments(questions, tmp_path / "out", "--base-url", base_url)) == 1
    assert capsys.readouterr().err == f"run_benchmark: {rb.BAD_BASE_URL}\n"
    assert cli.sent == []


def test_loader_returns_the_named_callable() -> None:
    assert rb.load_search("json:dumps") is json.dumps


def test_loader_refuses_a_module_it_cannot_import() -> None:
    with pytest.raises(rb.SearchLoadError):
        rb.load_search("no_such_module_xyz:search")


def test_base_url_comes_from_the_flag_then_the_variable_then_the_default(monkeypatch) -> None:
    monkeypatch.setenv("SF_API_BASE", "http://from-env:9000")
    assert rb.resolve_base_url("http://from-flag:9001") == "http://from-flag:9001"
    assert rb.resolve_base_url(None) == "http://from-env:9000"
    monkeypatch.delenv("SF_API_BASE")
    assert rb.resolve_base_url(None) == "http://127.0.0.1:8000"


def test_default_delay_keeps_under_40_requests_per_minute() -> None:
    assert rb.DEFAULT_DELAY_SECONDS >= 60 / 40
