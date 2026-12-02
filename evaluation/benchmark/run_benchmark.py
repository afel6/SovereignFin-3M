"""Benchmark runner: the full system (POST /ask) against a plain RAG baseline on the same LLM.

Usage:
    uv run --env-file .env python -m evaluation.benchmark.run_benchmark \\
      --questions evaluation/benchmark/questions.csv --out-dir evaluation/benchmark/results \\
      [--base-url URL] [--baseline-search module:function] [--delay-seconds S] \\
      [--timeout-seconds 100] [--target mock|real]
"""

import argparse
import csv
import importlib
import itertools
import math
import os
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, NoReturn

import httpx

from evaluation.benchmark.metrics import numeric_match, token_f1
from evaluation.benchmark.report import CATEGORIES, SYSTEMS, write_report
from orchestrator import llm

ASK_PATH = "/ask"
ASK_MODE = "cloud"
HTTP_OK = 200
URL_SCHEMES = ("http", "https")
DEFAULT_BASE_URL = "http://127.0.0.1:8000"
BASE_URL_VARIABLE = "SF_API_BASE"
DEFAULT_TIMEOUT_SECONDS = 100.0  # per /ask request, above the server's 90 s cap
# No published free-tier rate limit was found for the NVIDIA build API. The community-reported
# default is 40 requests per minute per key (unofficial; source:
# https://forums.developer.nvidia.com/t/request-for-nvidia-build-api-rate-limit-increase-40-rpm-200-rpm/377433).
# 60 / 40 = 1.5 s between calls, doubled because one /ask can make two or more model calls.
DEFAULT_DELAY_SECONDS = 3.0
TOP_K = 5  # passages the baseline puts into its prompt
BASELINE_TIER = "strong"  # the tier the server uses for synthesis
DEFAULT_SEARCH = "rag_engine.contrib.rag_search:search"
MS_PER_SECOND = 1000
LATENCY_DECIMALS = 1
F1_DECIMALS = 4
MAX_DELAY_SECONDS = (2**63 - 1) // 10**9  # time.sleep counts nanoseconds in 64 bits
MAX_TIMEOUT_SECONDS = (2**31 - 1) // 10**3  # a socket timeout is a C int of milliseconds
EXIT_FAILED = 1
EXIT_USAGE = 2
TARGETS = ("mock", "real")
QUESTION_COLUMNS = ("id", "category", "question", "gold_answer", "gold_number")
RESULT_COLUMNS = (
    "id",
    "category",
    "system_name",
    "answer",
    "latency_ms",
    "numeric_match",
    "token_f1",
    "error",
)
SYSTEM_PROMPT = (
    "You answer questions about US companies' 10-K filings. Answer only from the numbered "
    "passages in the user message. When the passages do not contain the answer, say that they "
    "do not contain it. Keep the answer to one or two sentences."
)
NO_COLON = "--baseline-search must look like module:function, for example " + DEFAULT_SEARCH
BAD_BASE_URL = "The base URL is not a valid URL."
# No path in it: stdout may be unable to encode the folder name.
WROTE_OUTPUTS = "run_benchmark: wrote results.csv, comparison.md, latency.png and accuracy.png"
DESCRIPTION = "Benchmark the full system (POST /ask) against a plain RAG baseline."

Search = Callable[..., Sequence[Any]]
Complete = Callable[..., str]


class SearchLoadError(Exception):
    """--baseline-search names no importable function; the message is one friendly line."""


class BaseUrlError(Exception):
    """The base URL cannot be called; the message is one friendly line."""


class QuestionsError(Exception):
    """The questions file cannot be used; the message is one friendly line."""


@dataclass(frozen=True)
class Question:
    id: str
    category: str
    question: str
    gold_answer: str
    gold_number: float | None


@dataclass(frozen=True)
class Outcome:
    answer: str
    latency_ms: float
    error: str  # "" when the call succeeded


def load_search(spec: str) -> Search:
    """The function named by "module:function", imported with importlib."""
    module_name, colon, function_name = spec.partition(":")
    if not (colon and module_name and function_name):
        raise SearchLoadError(NO_COLON)
    try:
        function = getattr(importlib.import_module(module_name), function_name)
    except Exception as err:  # an import can fail in any way; the run must not start
        raise SearchLoadError(f"--baseline-search: cannot import {spec}") from err
    if not callable(function):
        raise SearchLoadError(f"--baseline-search: {spec} is not a function")
    return function


def _question(row: dict[str, str]) -> Question:
    if any(row[column] is None for column in QUESTION_COLUMNS):  # a row shorter than the header
        raise QuestionsError(f"questions file: row {row['id']} is incomplete")
    if row["category"] not in CATEGORIES:
        raise QuestionsError(f"questions file: row {row['id']} has an unknown category")
    gold_number = None
    if row["category"] == "numeric":
        try:
            gold_number = float(row["gold_number"])
        except ValueError:
            gold_number = math.nan
        if not math.isfinite(gold_number):
            raise QuestionsError(f"questions file: row {row['id']} has no usable gold_number")
    return Question(row["id"], row["category"], row["question"], row["gold_answer"], gold_number)


def load_questions(path: Path) -> list[Question]:
    """The questions in file order."""
    try:
        with path.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            if not set(QUESTION_COLUMNS) <= set(reader.fieldnames or ()):
                raise QuestionsError("questions file: a required column is missing")
            questions = [_question(row) for row in reader]
    except OSError as err:
        raise QuestionsError(f"questions file: cannot read it ({err.strerror})") from None
    except UnicodeDecodeError:
        raise QuestionsError("questions file: it is not UTF-8 text") from None
    except csv.Error:
        raise QuestionsError("questions file: it is not readable as CSV") from None
    if not questions:
        raise QuestionsError("questions file: it holds no questions")
    return questions


def _elapsed_ms(start: float) -> float:
    return (time.perf_counter() - start) * MS_PER_SECOND


def _reply_answer(reply: httpx.Response) -> str | None:
    """The answer field of a JSON reply, or None when the body has none."""
    try:
        body = reply.json()
    except ValueError:
        return None
    answer = body.get("answer") if isinstance(body, dict) else None
    return answer if isinstance(answer, str) else None


def ask_system(client: httpx.Client, question: str, timeout_seconds: float) -> Outcome:
    """POST /ask in cloud mode; latency covers the whole request."""
    start = time.perf_counter()
    payload = {"question": question, "mode": ASK_MODE}
    try:
        reply = client.post(ASK_PATH, json=payload, timeout=timeout_seconds)
    except httpx.TimeoutException:
        return Outcome("", _elapsed_ms(start), "timeout")
    except httpx.TransportError:
        return Outcome("", _elapsed_ms(start), "connection error")
    except httpx.HTTPError:
        return Outcome("", _elapsed_ms(start), "request failed")
    latency_ms = _elapsed_ms(start)
    if latency_ms > timeout_seconds * MS_PER_SECOND:
        return Outcome("", latency_ms, "timeout")
    if reply.status_code != HTTP_OK:
        return Outcome("", latency_ms, f"http {reply.status_code}")
    answer = _reply_answer(reply)
    if answer is None:
        return Outcome("", latency_ms, "unreadable reply")
    return Outcome(answer, latency_ms, "")


def baseline_prompt(question: str, passages: Sequence[Any]) -> str:
    """The numbered passage texts, then the question."""
    numbered = "\n\n".join(f"[{n}] {p.text}" for n, p in enumerate(passages, start=1))
    return f"Passages:\n\n{numbered}\n\nQuestion: {question}"


def ask_baseline(search: Search, complete: Complete, question: str) -> Outcome:
    """Search, then one LLM call over the top passages; latency covers both."""
    start = time.perf_counter()
    try:
        passages = list(search(question, tickers=None, k=TOP_K))[:TOP_K]
        prompt = baseline_prompt(question, passages)
    except Exception as err:  # recorded on the row by type only; the run goes on
        return Outcome("", _elapsed_ms(start), f"search {type(err).__name__}")
    try:
        answer = complete(SYSTEM_PROMPT, prompt, tier=BASELINE_TIER)
    except llm.LLMError as err:
        return Outcome("", _elapsed_ms(start), f"llm {err.kind}")
    return Outcome(answer, _elapsed_ms(start), "")


def result_row(question: Question, system_name: str, outcome: Outcome) -> dict[str, str]:
    """One results.csv row; a row with an error scores 0 and 0.0."""
    matched = ""
    if question.gold_number is not None:
        hit = not outcome.error and numeric_match(outcome.answer, question.gold_number)
        matched = "1" if hit else "0"
    f1 = 0.0 if outcome.error else token_f1(outcome.answer, question.gold_answer)
    return {
        "id": question.id,
        "category": question.category,
        "system_name": system_name,
        "answer": outcome.answer,
        "latency_ms": str(round(outcome.latency_ms, LATENCY_DECIMALS)),
        "numeric_match": matched,
        "token_f1": str(round(f1, F1_DECIMALS)),
        "error": outcome.error,
    }


def write_results(rows: list[dict[str, str]], path: Path) -> None:
    # An answer may hold a lone surrogate, which UTF-8 cannot encode; it is written as its escape.
    with path.open("w", encoding="utf-8", errors="backslashreplace", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=RESULT_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def run_benchmark(
    questions_path: Path,
    out_dir: Path,
    *,
    client: httpx.Client,
    search: Search,
    complete: Complete,
    sleep: Callable[[float], object],
    delay_seconds: float = DEFAULT_DELAY_SECONDS,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    target: str = "real",
    run_date: date,
) -> list[dict[str, str]]:
    """Run both systems on every question in file order and write the four outputs."""
    questions = load_questions(questions_path)
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for index, (question, system_name) in enumerate(itertools.product(questions, SYSTEMS)):
        if index:
            sleep(delay_seconds)
        if system_name == "system":
            outcome = ask_system(client, question.question, timeout_seconds)
        else:
            outcome = ask_baseline(search, complete, question.question)
        rows.append(result_row(question, system_name, outcome))
    write_results(rows, out_dir / "results.csv")
    write_report(rows, out_dir, target=target, run_date=run_date)
    return rows


def resolve_base_url(flag: str | None) -> str:
    """--base-url, else SF_API_BASE, else the local server."""
    if flag is not None:
        return flag
    return os.environ.get(BASE_URL_VARIABLE) or DEFAULT_BASE_URL


def open_client(base_url: str) -> httpx.Client:
    """A client for the API that reads no proxy, certificate or login from the environment."""
    try:
        url = httpx.URL(base_url)
        url.raw_host.decode("ascii").encode("idna")  # as the socket does when it looks the host up
        usable = url.scheme in URL_SCHEMES and url.host != ""  # reading host decodes punycode
    except (httpx.InvalidURL, UnicodeError):
        usable = False
    if not usable:
        raise BaseUrlError(BAD_BASE_URL)
    return httpx.Client(base_url=url, trust_env=False)


def _seconds(minimum_exclusive: bool, maximum: int) -> Callable[[str], float]:
    def parse(text: str) -> float:
        try:
            value = float(text)
        except ValueError:
            value = math.nan
        if not 0 <= value <= maximum or (minimum_exclusive and value == 0):  # nan fails too
            bound = "above 0" if minimum_exclusive else "0 or more"
            limit = f"must be a number of seconds {bound}, at most {maximum}"
            raise argparse.ArgumentTypeError(limit)
        return value

    return parse


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.exit(EXIT_USAGE, f"run_benchmark: {message}\n")


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="run_benchmark", description=DESCRIPTION)
    parser.add_argument("--questions", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--base-url")
    parser.add_argument("--baseline-search", default=DEFAULT_SEARCH)
    delay, timeout = _seconds(False, MAX_DELAY_SECONDS), _seconds(True, MAX_TIMEOUT_SECONDS)
    parser.add_argument("--delay-seconds", type=delay, default=DEFAULT_DELAY_SECONDS)
    parser.add_argument("--timeout-seconds", type=timeout, default=DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument("--target", choices=TARGETS, default="real")
    return parser


def _fail(message: str) -> int:
    print(f"run_benchmark: {message}", file=sys.stderr)
    return EXIT_FAILED


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        search = load_search(args.baseline_search)
        client = open_client(resolve_base_url(args.base_url))
    except (SearchLoadError, BaseUrlError) as err:
        return _fail(str(err))
    options = {"delay_seconds": args.delay_seconds, "timeout_seconds": args.timeout_seconds}
    try:
        with client:
            run_benchmark(
                args.questions,
                args.out_dir,
                client=client,
                search=search,
                complete=llm.complete_text,
                sleep=time.sleep,
                target=args.target,
                run_date=date.today(),
                **options,
            )
    except QuestionsError as err:
        return _fail(str(err))
    except OSError as err:
        return _fail(f"cannot write the results ({err.strerror})")
    print(WROTE_OUTPUTS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
