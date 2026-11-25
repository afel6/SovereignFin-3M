"""No question of the cleaned 10-K dataset is refused by the safety screen."""

from pathlib import Path

import pandas as pd
import pytest

from orchestrator import safety

pytestmark = pytest.mark.needs_data

ROOT = Path(__file__).resolve().parents[2]
CLEANED = ROOT / "data" / "processed" / "cleaned_10k_reports.parquet"
EXPECTED_ROWS = 6987
SHOWN_REFUSALS = 5


def test_no_dataset_question_is_refused():
    frame = pd.read_parquet(CLEANED)
    assert len(frame) == EXPECTED_ROWS
    refused = [(q, safety.screen(q)) for q in frame["question"]]
    refused = [(q, category) for q, category in refused if category is not None]
    assert refused == [], f"{len(refused)} refused, first: {refused[:SHOWN_REFUSALS]}"
