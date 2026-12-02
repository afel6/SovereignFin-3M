"""Benchmark runner: both systems per question, recorded errors, the delay and the outputs."""

import csv
import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from evaluation.benchmark import run_benchmark as rb
from evaluation.benchmark.tests.conftest import (
    FAST_MODEL,
    PASSAGES,
    QUESTION_ROWS,
    STRONG_MODEL,
    Recorder,
    assert_outputs_written,
    read_results,
    transport_client,
)
from orchestrator import llm
from orchestrator.mock_server import app

# Starlette's TestClient warns on a per-request timeout; the runner sends one on purpose.
pytestmark = pytest.mark.filterwarnings("ignore:You should not use the 'timeout' argument")

RUN_DATE = date(2026, 12, 1)
DELAY = 7.5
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
        assert not any(f"passage-{n}-text" in user for n in range(5, len(PASSAGES)))


def test_scores_numeric_match_and_token_f1_from_the_gold_values(questions, tmp_path) -> None:
    answer = "Vendor revenue in Cupertino grew 12% to $1.2 billion."
    client = transport_client(lambda request: httpx.Response(200, json={"answer": answer}))
    run(questions, tmp_path / "out", client, Recorder())
    system = {r["id"]: r for r in read_results(tmp_path / "out") if r["system_name"] == "system"}
    assert system["q-num"]["numeric_match"] == "1"
    assert system["q-txt"]["numeric_match"] == ""
    assert system["q-sql"]["numeric_match"] == ""
    # 9 answer tokens; the gold values hold 3, 4 and 4, of which 3, 2 and 1 are in the answer.
    for row_id, expected in (("q-num", 6 / 12), ("q-txt", 4 / 13), ("q-sql", 2 / 13)):
        assert float(system[row_id]["token_f1"]) == pytest.approx(expected, abs=1e-4)


def test_latency_is_the_whole_post_or_the_search_plus_the_llm_call_in_ms(
    questions, tmp_path, monkeypatch
) -> None:
    clock = [0.0]

    def taking(seconds, call):
        def timed(*args: object, **kwargs: object):
            clock[0] += seconds
            return call(*args, **kwargs)

        return timed

    recorder = Recorder()
    recorder.search = taking(0.5, recorder.search)
    recorder.complete = taking(2.0, recorder.complete)
    recorder.sleep = taking(64.0, recorder.sleep)
    client = transport_client(taking(0.25, lambda _: httpx.Response(200, json={"answer": "ok"})))
    monkeypatch.setattr(rb.time, "perf_counter", lambda: clock[0])
    run(questions, tmp_path / "out", client, recorder)
    latencies = [row["latency_ms"] for row in read_results(tmp_path / "out")]
    assert latencies == ["250.0", "2500.0"] * 3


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


def test_an_answer_with_a_lone_surrogate_is_written(questions, tmp_path) -> None:
    body = b'{"answer": "cut \\ud83d off"}'
    client = transport_client(lambda request: httpx.Response(200, content=body))
    run(questions, tmp_path / "out", client, Recorder(answer="cut \ud83d off"))
    assert {row["answer"] for row in read_results(tmp_path / "out")} == {"cut \\ud83d off"}
    assert_outputs_written(tmp_path / "out")


def test_llm_error_is_recorded_on_baseline_rows_and_the_run_goes_on(questions, tmp_path) -> None:
    recorder = Recorder(complete_error=llm.LLMError("rate_limited", "429 from the provider"))
    run(questions, tmp_path / "out", TestClient(app), recorder)
    rows = read_results(tmp_path / "out")
    baseline = [row for row in rows if row["system_name"] == "baseline"]
    assert [row["error"] for row in baseline] == ["llm rate_limited"] * 3
    assert all(row["answer"] == "" for row in baseline)
    assert all(row["error"] == "" for row in rows if row["system_name"] == "system")
    assert_outputs_written(tmp_path / "out")


def failing_search(*args: object, **kwargs: object) -> list[SimpleNamespace]:
    raise ValueError("index missing")


def textless_search(*args: object, **kwargs: object) -> list[SimpleNamespace]:
    return [SimpleNamespace(context_id="ctx0")]


@pytest.mark.parametrize(
    ("search", "expected"),
    [(failing_search, "search ValueError"), (textless_search, "search AttributeError")],
)
def test_a_search_failure_is_recorded_on_the_baseline_row(
    questions, tmp_path, search, expected
) -> None:
    recorder = Recorder()
    recorder.search = search
    run(questions, tmp_path / "out", TestClient(app), recorder)
    baseline = [r for r in read_results(tmp_path / "out") if r["system_name"] == "baseline"]
    assert [row["error"] for row in baseline] == [expected] * 3
    assert recorder.completions == []


def test_comparison_names_models_target_date_and_the_database_note(questions, tmp_path) -> None:
    run(questions, tmp_path / "out", TestClient(app), Recorder())
    text = (tmp_path / "out" / "comparison.md").read_text(encoding="utf-8")
    assert STRONG_MODEL in text and FAST_MODEL in text
    assert "mock" in text and "2026-12-01" in text
    assert "no database access" in text
    assert b"\r" not in (tmp_path / "out" / "comparison.md").read_bytes()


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
