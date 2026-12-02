import csv
import io
from pathlib import Path

from atlas_kv.api import Triple

SAMPLE = Path(__file__).parents[1] / "samples" / "triples_sample.csv"
SAMPLE_ROW_LIMIT = 200


def read_sample() -> csv.DictReader:
    return csv.DictReader(io.StringIO(SAMPLE.read_text(encoding="utf-8")), strict=True)


def test_committed_sample_has_the_triple_columns_and_between_1_and_200_rows():
    reader = read_sample()
    assert reader.fieldnames == list(Triple.model_fields)
    assert 1 <= len(list(reader)) <= SAMPLE_ROW_LIMIT


def test_committed_sample_has_no_carriage_return():
    assert b"\r" not in SAMPLE.read_bytes()


def test_every_committed_sample_row_is_a_valid_triple():
    for row in read_sample():
        assert set(row) == set(Triple.model_fields), row
        Triple.model_validate(row)
