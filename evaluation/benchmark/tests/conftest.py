"""Shared helpers for the runner tests: the small questions file, the stub LLM and the recorder."""

import csv
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from orchestrator import llm

STRONG_MODEL = "test-strong-model"
FAST_MODEL = "test-fast-model"
PASSAGES = [SimpleNamespace(text=f"passage-{n}-text", context_id=f"ctx{n}") for n in range(7)]
FIXED_SENTENCE = "The passages say revenue was 12 percent higher."
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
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

    def __init__(
        self, complete_error: llm.LLMError | None = None, answer: str = FIXED_SENTENCE
    ) -> None:
        self.searches: list[tuple[tuple, dict]] = []
        self.completions: list[tuple[tuple, dict]] = []
        self.sleeps: list[float] = []
        self.complete_error = complete_error
        self.answer = answer

    def search(self, *args: object, **kwargs: object) -> list[SimpleNamespace]:
        self.searches.append((args, kwargs))
        return PASSAGES

    def complete(self, *args: object, **kwargs: object) -> str:
        self.completions.append((args, kwargs))
        if self.complete_error:
            raise self.complete_error
        return self.answer

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)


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
