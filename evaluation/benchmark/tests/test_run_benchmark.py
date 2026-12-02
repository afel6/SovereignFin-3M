"""Benchmark runner: both systems per question, recorded errors, the delay, outputs and the CLI."""

import csv
import json
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from evaluation.benchmark import run_benchmark as rb
from evaluation.benchmark.metrics import token_f1
from orchestrator import llm
from orchestrator.mock_server import app

# Starlette's TestClient warns on a per-request timeout; the runner sends one on purpose.
pytestmark = pytest.mark.filterwarnings("ignore:You should not use the 'timeout' argument")

RUN_DATE = date(2026, 12, 1)
DELAY = 7.5
STRONG_MODEL = "test-strong-model"
FAST_MODEL = "test-fast-model"
PASSAGE_COUNT = 7
PASSAGES = [SimpleNamespace(text=f"passage-{n}-text", context_id=f"ctx{n}") for n in range(7)]
FIXED_SENTENCE = "The passages say revenue was 12 percent higher."
REAL_CLIENT = httpx.Client
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
COLUMNS = [
    "id",
    "category",
    "system_name",
    "answer",
    "latency_ms",
    "numeric_match",
    "token_f1",
    "error",
]
QUESTION_ROWS = [
    ["id", "category", "question", "gold_answer", "gold_number", "ticker", "source"],
    ["q-num", "numeric", "What was revenue growth?", "Revenue grew 12%.", "12", "AAPL", "0001-a"],
    ["q-txt", "text", "Where is the head office?", "It is in Cupertino.", "", "AAPL", "0002-b"],
    ["q-sql", "sql", "Which vendors were paid late?", "Vendor 7 was late.", "", "", "late"],
]


@pytest.fixture
def questions(tmp_path: Path) -> Path:
    path = tmp_path / "questions.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        csv.writer(handle, lineterminator="\n").writerows(QUESTION_ROWS)
    return path


@pytest.fixture(autouse=True)
def stub_llm_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SF_LLM_PROVIDER", "stub")
    monkeypatch.setenv("SF_LLM_STRONG_MODEL", STRONG_MODEL)
    monkeypatch.setenv("SF_LLM_FAST_MODEL", FAST_MODEL)


class Recorder:
    """Fake search, fake complete_text and a recording sleep."""

    def __init__(self, complete_error: llm.LLMError | None = None) -> None:
        self.searches: list[tuple[tuple, dict]] = []
        self.completions: list[tuple[tuple, dict]] = []
        self.sleeps: list[float] = []
        self.complete_error = complete_error

    def search(self, *args: object, **kwargs: object) -> list[SimpleNamespace]:
        self.searches.append((args, kwargs))
        return PASSAGES

    def complete(self, *args: object, **kwargs: object) -> str:
        self.completions.append((args, kwargs))
        if self.complete_error:
            raise self.complete_error
        return FIXED_SENTENCE

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)


def run(questions: Path, out_dir: Path, client: httpx.Client, recorder: Recorder, **over):
    options = {"target": "mock", "run_date": RUN_DATE, "delay_seconds": DELAY, **over}
    return rb.run_benchmark(
        questions,
        out_dir,
        client=client,
        search=recorder.search,
        complete=recorder.complete,
        sleep=recorder.sleep,
        **options,
    )


def read_results(out_dir: Path) -> list[dict[str, str]]:
    with (out_dir / "results.csv").open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def transport_client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler), base_url="http://bench.test")


def assert_outputs_written(out_dir: Path) -> None:
    assert len(read_results(out_dir)) == 2 * (len(QUESTION_ROWS) - 1)
    assert (out_dir / "comparison.md").is_file()
    for chart in ("latency.png", "accuracy.png"):
        assert (out_dir / chart).read_bytes().startswith(PNG_SIGNATURE)


def test_mock_server_run_writes_two_rows_per_question_in_order(questions, tmp_path) -> None:
    out_dir = tmp_path / "results"
    run(questions, out_dir, TestClient(app), Recorder())
    with (out_dir / "results.csv").open(encoding="utf-8", newline="") as handle:
        assert next(csv.reader(handle)) == COLUMNS
    rows = read_results(out_dir)
    assert [(r["id"], r["system_name"]) for r in rows] == [
        (q, name) for q in ("q-num", "q-txt", "q-sql") for name in ("system", "baseline")
    ]
    assert all(row["error"] == "" for row in rows)
    assert all(row["answer"] for row in rows)
    assert b"\r" not in (out_dir / "results.csv").read_bytes()


def test_sleep_runs_before_every_call_but_the_first(questions, tmp_path) -> None:
    recorder = Recorder()
    run(questions, tmp_path / "out", TestClient(app), recorder)
    assert recorder.sleeps == [DELAY] * 5


def test_baseline_prompt_holds_the_top_five_passages_and_uses_the_strong_tier(
    questions, tmp_path
) -> None:
    recorder = Recorder()
    run(questions, tmp_path / "out", TestClient(app), recorder)
    assert recorder.searches[0] == (("What was revenue growth?",), {"tickers": None, "k": 5})
    assert len(recorder.completions) == len(QUESTION_ROWS) - 1
    for (system, user), kwargs in recorder.completions:
        assert kwargs == {"tier": "strong"}
        assert system == rb.SYSTEM_PROMPT
        assert all(f"passage-{n}-text" in user for n in range(5))
        assert not any(f"passage-{n}-text" in user for n in range(5, PASSAGE_COUNT))


def test_scores_numeric_match_and_token_f1_from_the_gold_values(questions, tmp_path) -> None:
    answer = "Revenue grew 12% to $1.2 billion."
    client = transport_client(lambda request: httpx.Response(200, json={"answer": answer}))
    run(questions, tmp_path / "out", client, Recorder())
    system = {r["id"]: r for r in read_results(tmp_path / "out") if r["system_name"] == "system"}
    assert system["q-num"]["numeric_match"] == "1"
    assert system["q-txt"]["numeric_match"] == ""
    assert system["q-sql"]["numeric_match"] == ""
    expected = token_f1(answer, "It is in Cupertino.")
    assert float(system["q-txt"]["token_f1"]) == pytest.approx(expected, abs=1e-4)
    expected = token_f1(answer, "Revenue grew 12%.")
    assert float(system["q-num"]["token_f1"]) == pytest.approx(expected, abs=1e-4)


def test_system_posts_the_question_in_cloud_mode_with_the_timeout(questions, tmp_path) -> None:
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={"answer": "ok"})

    run(questions, tmp_path / "out", transport_client(handler), Recorder())
    assert [request.url.path for request in sent] == ["/ask"] * 3
    assert json.loads(sent[0].content) == {"question": "What was revenue growth?", "mode": "cloud"}
    assert sent[0].extensions["timeout"]["read"] == rb.DEFAULT_TIMEOUT_SECONDS == 100


def test_http_503_is_recorded_on_system_rows_and_the_run_goes_on(questions, tmp_path) -> None:
    client = transport_client(
        lambda request: httpx.Response(503, json={"detail": "LLM unavailable"})
    )
    run(questions, tmp_path / "out", client, Recorder())
    rows = read_results(tmp_path / "out")
    system = [row for row in rows if row["system_name"] == "system"]
    assert [row["error"] for row in system] == ["http 503"] * 3
    assert all(row["answer"] == "" and row["token_f1"] == "0.0" for row in system)
    assert system[0]["numeric_match"] == "0"
    assert all(row["error"] == "" for row in rows if row["system_name"] == "baseline")
    assert_outputs_written(tmp_path / "out")


@pytest.mark.parametrize(
    ("failure", "expected"),
    [(httpx.ReadTimeout("slow"), "timeout"), (httpx.ConnectError("refused"), "connection error")],
)
def test_transport_failures_are_recorded_as_one_short_line(
    questions, tmp_path, failure, expected
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise failure

    run(questions, tmp_path / "out", transport_client(handler), Recorder())
    system = [r for r in read_results(tmp_path / "out") if r["system_name"] == "system"]
    assert [row["error"] for row in system] == [expected] * 3


def test_a_reply_that_completes_after_the_time_limit_is_a_timeout(questions, tmp_path) -> None:
    client = transport_client(lambda request: httpx.Response(200, json={"answer": "late"}))
    run(questions, tmp_path / "out", client, Recorder(), timeout_seconds=1e-9)
    system = [r for r in read_results(tmp_path / "out") if r["system_name"] == "system"]
    assert [(row["error"], row["answer"]) for row in system] == [("timeout", "")] * 3


def test_an_unreadable_200_body_is_recorded(questions, tmp_path) -> None:
    client = transport_client(lambda request: httpx.Response(200, text="not json"))
    run(questions, tmp_path / "out", client, Recorder())
    system = [r for r in read_results(tmp_path / "out") if r["system_name"] == "system"]
    assert [row["error"] for row in system] == ["unreadable reply"] * 3


def test_llm_error_is_recorded_on_baseline_rows_and_the_run_goes_on(questions, tmp_path) -> None:
    recorder = Recorder(complete_error=llm.LLMError("rate_limited", "429 from the provider"))
    run(questions, tmp_path / "out", TestClient(app), recorder)
    rows = read_results(tmp_path / "out")
    baseline = [row for row in rows if row["system_name"] == "baseline"]
    assert [row["error"] for row in baseline] == ["llm rate_limited"] * 3
    assert all(row["answer"] == "" for row in baseline)
    assert all(row["error"] == "" for row in rows if row["system_name"] == "system")
    assert_outputs_written(tmp_path / "out")


def test_a_search_failure_is_recorded_on_the_baseline_row(questions, tmp_path) -> None:
    recorder = Recorder()

    def failing_search(*args: object, **kwargs: object) -> list[SimpleNamespace]:
        raise ValueError("index missing")

    rb.run_benchmark(
        questions,
        tmp_path / "out",
        client=TestClient(app),
        search=failing_search,
        complete=recorder.complete,
        sleep=recorder.sleep,
        delay_seconds=0,
        target="mock",
        run_date=RUN_DATE,
    )
    baseline = [r for r in read_results(tmp_path / "out") if r["system_name"] == "baseline"]
    assert [row["error"] for row in baseline] == ["search ValueError"] * 3
    assert recorder.completions == []


def test_comparison_names_models_target_date_and_the_database_note(questions, tmp_path) -> None:
    run(questions, tmp_path / "out", TestClient(app), Recorder())
    text = (tmp_path / "out" / "comparison.md").read_text(encoding="utf-8")
    assert STRONG_MODEL in text and FAST_MODEL in text
    assert "mock" in text and "2026-12-01" in text
    assert "no database access" in text
    assert b"\r" not in (tmp_path / "out" / "comparison.md").read_bytes()
    for chart in ("latency.png", "accuracy.png"):
        assert (tmp_path / "out" / chart).read_bytes().startswith(PNG_SIGNATURE)


def test_comparison_says_default_for_an_empty_model_variable(
    questions, tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("SF_LLM_STRONG_MODEL", "")
    monkeypatch.delenv("SF_LLM_FAST_MODEL")
    run(questions, tmp_path / "out", TestClient(app), Recorder(), target="real")
    text = (tmp_path / "out" / "comparison.md").read_text(encoding="utf-8")
    assert "(SF_LLM_STRONG_MODEL): default" in text
    assert "(SF_LLM_FAST_MODEL): default" in text
    assert "real system" in text


def test_comparison_table_counts_errors_per_system(questions, tmp_path) -> None:
    recorder = Recorder(complete_error=llm.LLMError("not_configured", "no key"))
    run(questions, tmp_path / "out", TestClient(app), recorder)
    text = (tmp_path / "out" / "comparison.md").read_text(encoding="utf-8")
    assert "| Errors | 0 | 3 |" in text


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


def test_cli_wires_the_llm_client_the_default_delay_and_the_base_url(
    questions, tmp_path, monkeypatch, capsys
) -> None:
    recorder, stub = Recorder(), llm.StubLLM([FIXED_SENTENCE] * 3)
    opened: list[httpx.Client] = []

    def open_client(base_url: str) -> httpx.Client:
        handler = httpx.MockTransport(lambda request: httpx.Response(200, json={"answer": "ok"}))
        opened.append(REAL_CLIENT(transport=handler, base_url=base_url))
        return opened[-1]

    monkeypatch.setitem(sys.modules, "fake_search", SimpleNamespace(search=recorder.search))
    monkeypatch.setattr(llm, "stub", stub)
    monkeypatch.setattr(httpx, "Client", open_client)
    monkeypatch.setattr(rb.time, "sleep", recorder.sleep)
    argv = ["--questions", str(questions), "--out-dir", str(tmp_path / "new" / "out")]
    argv += ["--base-url", "http://bench.test", "--baseline-search", "fake_search:search"]
    assert rb.main(argv) == 0
    assert len(capsys.readouterr().out.strip().splitlines()) == 1
    assert [client.base_url.host for client in opened] == ["bench.test"]
    assert recorder.sleeps == [rb.DEFAULT_DELAY_SECONDS] * 5
    assert [call.tier for call in stub.calls] == ["strong"] * 3
    rows = read_results(tmp_path / "new" / "out")
    assert {r["answer"] for r in rows} == {"ok", FIXED_SENTENCE}
    comparison = (tmp_path / "new" / "out" / "comparison.md").read_text(encoding="utf-8")
    assert "real system" in comparison


def test_cli_rejects_a_base_url_that_is_not_a_url(questions, tmp_path, capsys) -> None:
    argv = ["--questions", str(questions), "--out-dir", str(tmp_path / "out")]
    assert rb.main([*argv, "--baseline-search", "json:dumps", "--base-url", "http://host:x"]) == 1
    assert len(capsys.readouterr().err.strip().splitlines()) == 1


def test_loader_returns_the_named_callable() -> None:
    assert rb.load_search("json:dumps") is json.dumps


@pytest.mark.parametrize("spec", ["nocolon", "no_such_module_xyz:search", "json:no_such_name"])
def test_loader_refuses_what_it_cannot_import(spec: str) -> None:
    with pytest.raises(rb.SearchLoadError):
        rb.load_search(spec)


def test_base_url_comes_from_the_flag_then_the_variable_then_the_default(monkeypatch) -> None:
    monkeypatch.setenv("SF_API_BASE", "http://from-env:9000")
    assert rb.resolve_base_url("http://from-flag:9001") == "http://from-flag:9001"
    assert rb.resolve_base_url(None) == "http://from-env:9000"
    monkeypatch.delenv("SF_API_BASE")
    assert rb.resolve_base_url(None) == "http://127.0.0.1:8000"


def test_default_delay_keeps_under_40_requests_per_minute() -> None:
    assert rb.DEFAULT_DELAY_SECONDS >= 60 / 40
