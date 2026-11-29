import csv
import os
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq
import pytest

from atlas_kv.api import Triple
from atlas_kv.contrib import extract_triples as m5
from orchestrator.llm import LLMError


def cleaned(count=1):
    return pd.DataFrame(
        [
            {
                "row_id": f"row-{i}",
                "ticker": "ACME",
                "company_name": "Acme Corp",
                "context": "Acme sells cloud computing services in Texas.",
            }
            for i in range(count)
        ]
    )


def candidate(**overrides):
    return {
        "head": "Wrong Inc",
        "relation": "offers_product",
        "tail": "cloud computing services",
        "confidence": 0.9,
    } | overrides


def fake(*items):
    def complete(system, user, schema, *, tier="fast", mode="cloud"):
        return schema.model_validate({"candidates": items})

    return complete


@pytest.fixture(autouse=True)
def stub_provider(monkeypatch):
    monkeypatch.setenv("SF_LLM_PROVIDER", "stub")


@pytest.mark.parametrize(
    ("overrides", "tail", "reason"),
    [
        ({}, "cloud computing services", None),
        ({"tail": "Cloud Computing"}, "Cloud Computing", None),
        ({"tail": "  Texas  "}, "Texas", None),
        ({"tail": "quantum networks"}, None, "tail_not_in_context"),
        ({"tail": "$4.2 billion"}, None, "numeric_tail"),
        ({"tail": "2023"}, None, "numeric_tail"),
        ({"tail": "Acme2"}, None, "numeric_tail"),
        ({"tail": "   "}, None, "empty_tail"),
        ({"relation": "sells_stuff"}, None, "unknown_relation"),
        ({"confidence": 1.5}, None, "confidence_out_of_range"),
        ({"confidence": -0.1}, None, "confidence_out_of_range"),
        ({"confidence": float("nan")}, None, "confidence_out_of_range"),
        ({"confidence": 0}, "cloud computing services", None),
        ({"confidence": 1}, "cloud computing services", None),
    ],
)
def test_grounding(overrides, tail, reason):
    triples, rejected, errors = m5.extract_triples(cleaned(), complete=fake(candidate(**overrides)))
    assert not errors
    if reason:
        assert triples == []
        assert rejected == {reason: 1}
        return
    assert not rejected
    (triple,) = triples
    assert (triple.head, triple.tail, triple.ticker) == ("Acme Corp", tail, "ACME")
    assert (triple.source, triple.source_id) == ("tenk", "row-0")
    assert triple.extractor


def test_multiple_candidates():
    triples, rejected, errors = m5.extract_triples(
        cleaned(),
        complete=fake(candidate(), candidate(tail=" "), candidate(tail="unknown")),
    )
    assert len(triples) == 1
    assert rejected == {"empty_tail": 1, "tail_not_in_context": 1}
    assert not errors


def test_failed_row_does_not_stop_extraction():
    calls = iter([False, True, False])

    def complete(*args, **kwargs):
        if next(calls):
            raise LLMError("rate_limited", "Test rate limit")
        return fake(candidate())(*args, **kwargs)

    triples, rejected, errors = m5.extract_triples(cleaned(3), complete=complete)
    assert [triple.source_id for triple in triples] == ["row-0", "row-2"]
    assert not rejected
    assert errors == {"rate_limited": 1}


def test_cli_unconfigured(tmp_path, monkeypatch, capsys):
    source = tmp_path / "cleaned.parquet"
    output = tmp_path / "triples.parquet"
    cleaned().to_parquet(source, index=False)

    def complete(*args, **kwargs):
        raise LLMError("not_configured", "Test missing configuration")

    monkeypatch.setattr(m5, "complete_json", complete)
    assert m5.main(["--cleaned", str(source), "--out", str(output)]) == 1
    captured = capsys.readouterr()
    lines = (captured.out + captured.err).splitlines()
    assert len(lines) == 1
    assert "not configured" in lines[0].lower()
    assert not output.exists()


@pytest.mark.parametrize("delay", [0, 0.25])
def test_cli_limit_delay_and_round_trip(tmp_path, monkeypatch, capsys, delay):
    source = tmp_path / "cleaned.parquet"
    output = tmp_path / "kg" / "triples.parquet"
    sample = tmp_path / "samples" / "sample.csv"
    cleaned(3).to_parquet(source, index=False)
    calls = []
    sleeps = []

    def complete(*args, **kwargs):
        calls.append(1)
        return fake(candidate())(*args, **kwargs)

    monkeypatch.setattr(m5, "complete_json", complete)
    monkeypatch.setattr(m5.time, "sleep", sleeps.append)
    assert (
        m5.main(
            [
                "--cleaned",
                str(source),
                "--out",
                str(output),
                "--limit",
                "2",
                "--delay-seconds",
                str(delay),
                "--sample-out",
                str(sample),
            ]
        )
        == 0
    )
    assert len(calls) == 2
    assert sleeps == ([delay] if delay else [])
    table = pq.read_table(output)
    assert str(table.schema.field("relation").type) == "string"
    expected, _, _ = m5.extract_triples(cleaned(2), complete=fake(candidate()))
    assert [Triple.model_validate(row) for row in table.to_pylist()] == expected
    assert "accepted=2" in capsys.readouterr().out
    with sample.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        assert reader.fieldnames == list(Triple.model_fields)
        assert len(list(reader)) == 2
    assert b"\r" not in sample.read_bytes()


def test_sample_cap(tmp_path, monkeypatch):
    source = tmp_path / "cleaned.parquet"
    output = tmp_path / "triples.parquet"
    sample = tmp_path / "sample.csv"
    cleaned().to_parquet(source, index=False)
    monkeypatch.setattr(m5, "complete_json", fake(*[candidate()] * 201))
    assert (
        m5.main(["--cleaned", str(source), "--out", str(output), "--sample-out", str(sample)]) == 0
    )
    assert pq.read_table(output).num_rows == 201
    assert len(sample.read_text(encoding="utf-8").splitlines()) == 201


def test_cli_zero_rows_writes_typed_parquet(tmp_path, monkeypatch):
    source = tmp_path / "cleaned.parquet"
    output = tmp_path / "triples.parquet"
    cleaned().to_parquet(source, index=False)

    def complete(*args, **kwargs):
        pytest.fail("A zero-row run should make no LLM calls")

    monkeypatch.setattr(m5, "complete_json", complete)
    assert m5.main(["--cleaned", str(source), "--out", str(output), "--limit", "0"]) == 0
    table = pq.read_table(output)
    assert table.num_rows == 0
    assert table.column_names == list(Triple.model_fields)
    assert str(table.schema.field("relation").type) == "string"


def test_cli_missing_input_is_one_line(tmp_path, capsys):
    assert (
        m5.main(
            [
                "--cleaned",
                str(tmp_path / "missing.parquet"),
                "--out",
                str(tmp_path / "triples.parquet"),
            ]
        )
        == 1
    )
    assert len(capsys.readouterr().out.splitlines()) == 1


@pytest.mark.needs_data
def test_live_extraction(tmp_path, monkeypatch):
    monkeypatch.setenv("SF_LLM_PROVIDER", "nvidia")
    source = Path("data/processed/cleaned_10k_reports.parquet")
    assert source.is_file(), "Build the reference cleaned Parquet file before the live test."
    key_configured = bool(os.environ.get("NVIDIA_API_KEY", "").strip())
    assert key_configured, "Load NVIDIA_API_KEY before the live test."
    output = tmp_path / "triples.parquet"
    assert m5.main(["--cleaned", str(source), "--out", str(output), "--limit", "20"]) == 0
    rows = pd.read_parquet(source).head(20).set_index("row_id")
    triples = [Triple.model_validate(row) for row in pq.read_table(output).to_pylist()]
    assert triples, "The live model returned no accepted triples."
    for triple in triples:
        row = rows.loc[triple.source_id]
        assert triple.tail.casefold() in row.context.casefold()
        assert not any(char.isdigit() for char in triple.tail)
        assert triple.head == row.company_name
        assert triple.ticker == row.ticker
