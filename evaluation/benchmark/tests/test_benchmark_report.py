"""comparison.md: which rows each number covers, the notes; and what the two charts draw."""

from datetime import date
from pathlib import Path

import pytest

from evaluation.benchmark import report

RUN_DATE = date(2026, 12, 1)
SYSTEM_LATENCIES = (10, 20, 30, 40, 50)


def row(category: str, name: str, latency: float, match: str, f1: float, error: str = ""):
    return {
        "id": f"{category}-{latency}",
        "category": category,
        "system_name": name,
        "answer": "",
        "latency_ms": str(latency),
        "numeric_match": match,
        "token_f1": str(f1),
        "error": error,
    }


# The system: numeric match 1 of 2, text F1 (0.4 + 0.8) / 2, p50 30 and p95 48 over all five rows.
ROWS = [
    row("numeric", "system", SYSTEM_LATENCIES[0], "1", 0.1),
    row("numeric", "system", SYSTEM_LATENCIES[1], "0", 0.3),
    row("text", "system", SYSTEM_LATENCIES[2], "", 0.4),
    row("text", "system", SYSTEM_LATENCIES[3], "", 0.8),
    row("sql", "system", SYSTEM_LATENCIES[4], "", 1.0),
    row("numeric", "baseline", 100, "0", 0.0, "llm timeout"),
    row("numeric", "baseline", 100, "0", 0.5),
    row("text", "baseline", 100, "", 0.25),
    row("text", "baseline", 100, "", 0.25),
    row("sql", "baseline", 100, "", 0.0, "llm timeout"),
]


def test_overall_table_takes_each_number_from_its_rows() -> None:
    lines = report.render_comparison(ROWS, "real", RUN_DATE).splitlines()
    assert "| Numeric match rate (numeric rows) | 0.50 | 0.00 |" in lines
    assert "| Mean token F1 (text rows) | 0.600 | 0.250 |" in lines
    assert "| Latency p50 (ms) | 30.0 | 100.0 |" in lines
    assert "| Latency p95 (ms) | 48.0 | 100.0 |" in lines
    assert "| Errors | 0 | 2 |" in lines


def test_category_table_has_rows_f1_and_a_match_rate_on_numeric_only() -> None:
    lines = report.render_comparison(ROWS, "real", RUN_DATE).splitlines()
    assert "| numeric | 2 | 0.200 | 0.250 | 0.50 | 0.00 |" in lines
    assert "| text | 2 | 0.600 | 0.250 | n/a | n/a |" in lines
    assert "| sql | 1 | 1.000 | 0.000 | n/a | n/a |" in lines


def test_a_stub_run_says_that_no_baseline_answer_comes_from_a_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SF_LLM_PROVIDER", "stub")
    assert report.STUB_NOTE in report.render_comparison(ROWS, "mock", RUN_DATE)
    monkeypatch.setenv("SF_LLM_PROVIDER", "nvidia")
    assert report.STUB_NOTE not in report.render_comparison(ROWS, "mock", RUN_DATE)


@pytest.mark.parametrize("variable", ["SF_LLM_STRONG_MODEL", "SF_LLM_FAST_MODEL"])
def test_a_model_name_with_a_lone_surrogate_is_written(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, variable: str
) -> None:
    monkeypatch.setenv(variable, "model-\udc80")  # how Linux holds a byte that is not UTF-8
    report.write_report(ROWS, tmp_path, target="real", run_date=RUN_DATE)
    text = (tmp_path / "comparison.md").read_text(encoding="utf-8")
    assert f"({variable}): model-\\udc80\n" in text


def test_charts_draw_grouped_bars_with_a_title_labels_and_a_legend(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    drawn = {}
    monkeypatch.setattr(
        report.Figure, "savefig", lambda figure, path, **_: drawn.update({path.name: figure})
    )
    report.write_charts({name: report.summarize(ROWS, name) for name in report.SYSTEMS}, tmp_path)
    assert drawn["accuracy.png"].axes[0].get_ylim() == (0, 1)
    bar_labels = [text.get_text() for text in drawn["accuracy.png"].axes[0].texts]
    assert bar_labels == ["0.50", "0.60", "0.00", "0.25"]
    heights = {}
    for name, figure in drawn.items():
        axes = figure.axes[0]
        assert axes.get_title() and axes.get_xlabel() and axes.get_ylabel()
        legend = [text.get_text() for text in axes.get_legend().get_texts()]
        assert legend == list(report.SYSTEM_LABELS.values())
        heights[name] = [[bar.get_height() for bar in group] for group in axes.containers]
    assert heights["latency.png"] == [pytest.approx([30, 48]), pytest.approx([100, 100])]
    assert heights["accuracy.png"] == [pytest.approx([0.5, 0.6]), pytest.approx([0.0, 0.25])]
