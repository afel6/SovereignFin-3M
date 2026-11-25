"""The safety layer leaves the cleaned 10-K dataset alone: no question refused, no answer edited."""

from pathlib import Path

import pandas as pd
import pytest

from orchestrator import safety

pytestmark = pytest.mark.needs_data

ROOT = Path(__file__).resolve().parents[2]
CLEANED = ROOT / "data" / "processed" / "cleaned_10k_reports.parquet"
EXPECTED_ROWS = 6987
SHOWN_ROWS = 5


@pytest.fixture(scope="module")
def frame() -> pd.DataFrame:
    rows = pd.read_parquet(CLEANED)
    assert len(rows) == EXPECTED_ROWS
    return rows


def test_no_dataset_question_is_refused(frame):
    refused = [(q, safety.screen(q)) for q in frame["question"]]
    refused = [(q, category) for q, category in refused if category is not None]
    assert refused == [], f"{len(refused)} refused, first: {refused[:SHOWN_ROWS]}"


def test_dataset_answers_pass_link_stripping_byte_identical(frame):
    """An answer whose links its evidence backs comes back unchanged, rendering step included."""
    changed = [a for a in frame["answer"] if safety.strip_links(a, [a]) != a]
    assert changed == [], f"{len(changed)} changed, first: {changed[:SHOWN_ROWS]}"
