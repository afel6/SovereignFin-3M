"""Telling a reply to "Which company do you mean?" from a new question."""

import pytest

from orchestrator import followup


@pytest.mark.parametrize(
    "turn",
    [
        "Apple",
        "Apple Inc.",
        "I mean Apple",
        "What about Tesla?",
        "for Microsoft, please",
        "$AAPL",
        "AAPL",
        "Apple, in 2023",
        "",
    ],
)
def test_company_only_turn_answers_the_clarification(turn):
    """Fails if a turn that only names a company (with filler or a year) starts a new question."""
    assert followup.answers_clarify(turn) is True


@pytest.mark.parametrize(
    "turn",
    [
        "What were Apple's total net sales in 2023?",
        "Which vendors supply Intuit?",
        "How many vendors does Apple have?",
        "Show the top anomalies for Tesla",
    ],
)
def test_self_contained_question_does_not_answer_the_clarification(turn):
    """Fails if a turn with words beyond company, filler and digits joins the old question."""
    assert followup.answers_clarify(turn) is False
