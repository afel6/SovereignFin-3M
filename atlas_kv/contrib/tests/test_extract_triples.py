import csv
import json
import os
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq
import pytest

from atlas_kv.api import Triple
from atlas_kv.contrib import extract_triples as m5
from orchestrator import llm
from orchestrator.llm import LLMError

CONTEXT = "Acme sells cloud computing services in Texas."


def cleaned(count=1, context=CONTEXT):
    return pd.DataFrame(
        [
            {
                "row_id": f"row-{i}",
                "ticker": "ACME",
                "company_name": "Acme Corp",
                "context": context,
            }
            for i in range(count)
        ]
    )


def write_cleaned(tmp_path, frame):
    source = tmp_path / "cleaned.parquet"
    frame.to_parquet(source, index=False)
    return source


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


def recording(calls, *items):
    def complete(*args, **kwargs):
        calls.append(args)
        return fake(*items)(*args, **kwargs)

    return complete


def one_line(text):
    lines = text.splitlines()
    assert len(lines) == 1, text
    assert lines[0].startswith("extract_triples: ")
    return lines[0]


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


@pytest.mark.parametrize(("place", "tail"), [("Straße", "STRASSE"), ("STRASSE", "Straße")])
def test_grounding_uses_casefold_not_lower(place, tail):
    triples, rejected, errors = m5.extract_triples(
        cleaned(context=f"Acme has its head office on the {place} in Berlin."),
        complete=fake(candidate(relation="headquartered_in", tail=tail)),
    )
    assert (rejected, errors) == ({}, {})
    assert [triple.tail for triple in triples] == [tail]


def test_multiple_candidates():
    triples, rejected, errors = m5.extract_triples(
        cleaned(),
        complete=fake(candidate(), candidate(tail=" "), candidate(tail="unknown")),
    )
    assert len(triples) == 1
    assert rejected == {"empty_tail": 1, "tail_not_in_context": 1}
    assert not errors


def test_malformed_candidate_keeps_the_valid_ones(monkeypatch):
    malformed = [candidate(confidence=None), candidate(tail=None), candidate(relation=7), "x"]
    reply = json.dumps({"candidates": [candidate(), *malformed]})
    stub = llm.StubLLM([reply])
    monkeypatch.setattr(llm, "stub", stub)
    triples, rejected, errors = m5.extract_triples(cleaned())
    assert [(triple.tail, triple.confidence) for triple in triples] == [
        ("cloud computing services", 0.9)
    ]
    assert rejected == {"malformed_candidate": len(malformed)}
    assert not errors
    assert len(stub.calls) == 1
    system_message = stub.calls[0].messages[0]["content"]
    assert '"required": ["relation", "tail", "confidence"]' in system_message


def test_identical_triples_are_kept_once():
    triples, rejected, errors = m5.extract_triples(
        cleaned(2),
        complete=fake(
            candidate(),
            candidate(confidence=0.5),
            candidate(tail=" cloud computing services "),
            candidate(tail="Texas"),
            candidate(relation="uses_technology"),
        ),
    )
    assert (rejected, errors) == ({}, {})
    assert [
        (triple.source_id, triple.relation.value, triple.tail, triple.confidence)
        for triple in triples
    ] == [
        (row_id, relation, tail, confidence)
        for row_id in ("row-0", "row-1")
        for relation, tail, confidence in [
            ("offers_product", "cloud computing services", 0.9),
            ("offers_product", "Texas", 0.9),
            ("uses_technology", "cloud computing services", 0.9),
        ]
    ]


@pytest.mark.parametrize(
    ("provider", "model", "extractor"),
    [
        ("openai_compatible", " test/model ", "llm: test/model "),
        (" stub ", None, "llm: stub "),
        ("nvidia", None, f"llm:{llm.DEFAULT_MODELS['fast']}"),
    ],
)
def test_extractor_reads_the_environment_as_given(monkeypatch, provider, model, extractor):
    monkeypatch.setenv("SF_LLM_PROVIDER", provider)
    monkeypatch.delenv("SF_LLM_BASE_URL", raising=False)
    if model is None:
        monkeypatch.delenv("SF_LLM_FAST_MODEL", raising=False)
    else:
        monkeypatch.setenv("SF_LLM_FAST_MODEL", model)
    (triple,), _, _ = m5.extract_triples(cleaned(), complete=fake(candidate()))
    assert triple.extractor == extractor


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


def test_cli_summary_line(tmp_path, monkeypatch, capsys):
    source = write_cleaned(tmp_path, cleaned(3))
    replies = iter(
        [
            fake(candidate()),
            fake(candidate(tail="quantum networks")),
            None,
        ]
    )

    def complete(*args, **kwargs):
        reply = next(replies)
        if reply is None:
            raise LLMError("rate_limited", "Test rate limit")
        return reply(*args, **kwargs)

    monkeypatch.setattr(m5, "complete_json", complete)
    argv = ["--cleaned", str(source), "--out", str(tmp_path / "t.parquet"), "--delay-seconds", "0"]
    assert m5.main(argv) == 0
    captured = capsys.readouterr()
    assert captured.out == (
        "accepted=1 rejected={'tail_not_in_context': 1} errors={'rate_limited': 1}\n"
    )
    assert captured.err == ""


def test_cli_unconfigured(tmp_path, monkeypatch, capsys):
    output = tmp_path / "triples.parquet"
    source = write_cleaned(tmp_path, cleaned())
    message = "Cloud mode is not configured: set the test provider."

    def complete(*args, **kwargs):
        raise LLMError("not_configured", message)

    monkeypatch.setattr(m5, "complete_json", complete)
    assert m5.main(["--cleaned", str(source), "--out", str(output)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert one_line(captured.err) == f"extract_triples: {message}"
    assert "Traceback" not in captured.err
    assert not output.exists()


@pytest.mark.parametrize(
    "option",
    [
        ["--limit", "-1"],
        ["--delay-seconds", "-1"],
        ["--delay-seconds", "nan"],
        ["--delay-seconds", "1e300"],
        ["--delay-seconds", "9223372036.854776"],
    ],
)
def test_cli_bad_option_is_one_line(tmp_path, monkeypatch, capsys, option):
    source = write_cleaned(tmp_path, cleaned())
    calls = []
    monkeypatch.setattr(m5, "complete_json", recording(calls, candidate()))
    argv = ["--cleaned", str(source), "--out", str(tmp_path / "t.parquet"), *option]
    assert m5.main(argv) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    one_line(captured.err)
    assert calls == []


@pytest.mark.parametrize("column", m5.INPUT_COLUMNS)
def test_cli_null_in_required_column_is_one_line(tmp_path, monkeypatch, capsys, column):
    frame = cleaned(2)
    frame.loc[1, column] = None
    source = write_cleaned(tmp_path, frame)
    calls = []
    monkeypatch.setattr(m5, "complete_json", recording(calls, candidate()))
    assert m5.main(["--cleaned", str(source), "--out", str(tmp_path / "t.parquet")]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    one_line(captured.err)
    assert calls == []


@pytest.mark.parametrize(
    ("target", "option", "other"),
    [
        (["--out", "folder"], "--out", "--sample-out"),
        (["--out", "file/triples.parquet"], "--out", "--sample-out"),
        (["--out", "t.parquet", "--sample-out", "folder"], "--sample-out", "--out"),
        (["--out", "t.parquet", "--sample-out", "file/sample.csv"], "--sample-out", "--out"),
    ],
)
def test_cli_unwritable_output_fails_before_any_llm_call(
    tmp_path, monkeypatch, capsys, target, option, other
):
    source = write_cleaned(tmp_path, cleaned())
    (tmp_path / "folder").mkdir()
    (tmp_path / "file").write_text("", encoding="utf-8")
    calls = []
    monkeypatch.setattr(m5, "complete_json", recording(calls, candidate()))
    paths = [value if value.startswith("--") else str(tmp_path / value) for value in target]
    assert m5.main(["--cleaned", str(source), *paths]) == 1
    assert calls == []
    captured = capsys.readouterr()
    assert captured.out == ""
    line = one_line(captured.err)
    assert option in line
    assert other not in line


def test_cli_output_folders_removed_during_the_run_are_made_again(tmp_path, monkeypatch, capsys):
    source = write_cleaned(tmp_path, cleaned())
    output = tmp_path / "kg" / "triples.parquet"
    sample = tmp_path / "samples" / "sample.csv"

    def complete(*args, **kwargs):
        output.parent.rmdir()
        sample.parent.rmdir()
        return fake(candidate())(*args, **kwargs)

    monkeypatch.setattr(m5, "complete_json", complete)
    argv = ["--cleaned", str(source), "--out", str(output), "--sample-out", str(sample)]
    assert m5.main(argv) == 0
    assert capsys.readouterr().err == ""
    assert pq.read_table(output).num_rows == 1
    assert len(sample.read_text(encoding="utf-8").splitlines()) == 2


def test_cli_write_failure_is_one_line(tmp_path, monkeypatch, capsys):
    source = write_cleaned(tmp_path, cleaned())
    monkeypatch.setattr(m5, "complete_json", fake(candidate()))

    def fail(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(m5.pq, "write_table", fail)
    assert m5.main(["--cleaned", str(source), "--out", str(tmp_path / "t.parquet")]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "disk full" not in one_line(captured.err)


@pytest.mark.parametrize("delay", [0, 0.25, 9223372036.854775])
def test_cli_limit_delay_and_round_trip(tmp_path, monkeypatch, capsys, delay):
    output = tmp_path / "kg" / "triples.parquet"
    sample = tmp_path / "samples" / "sample.csv"
    source = write_cleaned(tmp_path, cleaned(3))
    calls = []
    sleeps = []
    monkeypatch.setattr(m5, "complete_json", recording(calls, candidate()))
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
    output = tmp_path / "triples.parquet"
    sample = tmp_path / "sample.csv"
    source = write_cleaned(tmp_path, cleaned(m5.SAMPLE_MAX_ROWS + 1))
    monkeypatch.setattr(m5, "complete_json", fake(candidate()))
    argv = ["--cleaned", str(source), "--out", str(output), "--sample-out", str(sample)]
    assert m5.main([*argv, "--delay-seconds", "0"]) == 0
    assert pq.read_table(output).num_rows == m5.SAMPLE_MAX_ROWS + 1
    header_and_rows = sample.read_text(encoding="utf-8").splitlines()
    assert len(header_and_rows) == m5.SAMPLE_MAX_ROWS + 1


def test_cli_zero_rows_writes_typed_parquet(tmp_path, monkeypatch):
    output = tmp_path / "triples.parquet"
    source = write_cleaned(tmp_path, cleaned())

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
    captured = capsys.readouterr()
    assert captured.out == ""
    one_line(captured.err)


def assert_one_row_extracted(tmp_path, monkeypatch, capsys, source):
    monkeypatch.setattr(m5, "complete_json", fake(candidate()))
    output = tmp_path / "triples.parquet"
    assert m5.main(["--cleaned", str(source), "--out", str(output), "--delay-seconds", "0"]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert captured.out.startswith("accepted=1 ")
    assert pq.read_table(output).column("source_id").to_pylist() == ["row-0"]


@pytest.mark.parametrize(
    "metadata",
    [b'{"index_columns": 5}', b'{"columns": [{}]}', b"[1]", b"null", b"not json", b"\xff{"],
)
def test_cli_reads_the_columns_whatever_the_pandas_metadata_holds(
    tmp_path, monkeypatch, capsys, metadata
):
    source = write_cleaned(tmp_path, cleaned())
    pq.write_table(pq.read_table(source).replace_schema_metadata({b"pandas": metadata}), source)
    assert_one_row_extracted(tmp_path, monkeypatch, capsys, source)


def test_cli_reads_a_required_column_stored_as_the_index(tmp_path, monkeypatch, capsys):
    source = tmp_path / "cleaned.parquet"
    cleaned().set_index("row_id").to_parquet(source)
    assert_one_row_extracted(tmp_path, monkeypatch, capsys, source)


@pytest.mark.parametrize(
    ("name", "metadata"), [(b"pandas.period", b"{}"), (b"pandas.interval", b"[1]")]
)
def test_cli_undecodable_column_type_is_one_line(tmp_path, monkeypatch, capsys, name, metadata):
    # write_cleaned goes through pandas, which registers these column types with pyarrow.
    source = write_cleaned(tmp_path, cleaned())
    table = pq.read_table(source)
    annotation = {b"ARROW:extension:name": name, b"ARROW:extension:metadata": metadata}
    schema = table.schema.set(0, table.schema.field(0).with_metadata(annotation))
    pq.write_table(table.cast(schema), source)
    calls = []
    monkeypatch.setattr(m5, "complete_json", recording(calls, candidate()))
    argv = ["--cleaned", str(source), "--out", str(tmp_path / "t.parquet")]
    assert m5.main(argv) == 1
    assert calls == []
    captured = capsys.readouterr()
    assert captured.out == ""
    one_line(captured.err)


def test_cli_unresolvable_path_is_one_line(tmp_path, monkeypatch, capsys):
    def fail(self, strict=False):
        raise OSError("bad path")

    argv = ["--cleaned", str(tmp_path / "c.parquet"), "--out", str(tmp_path / "t.parquet")]
    with monkeypatch.context() as patch:
        patch.setattr(m5.Path, "resolve", fail)
        assert m5.main(argv) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "bad path" not in one_line(captured.err)


@pytest.mark.needs_data
def test_live_extraction(tmp_path, monkeypatch):
    monkeypatch.setenv("SF_LLM_PROVIDER", "nvidia")
    source = Path(__file__).parents[3] / "data" / "processed" / "cleaned_10k_reports.parquet"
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
