"""Knowledge-graph keyword routing: which questions add the kg route, and that SQL rules win."""

import pytest

from orchestrator.routing import Decision, decide, rule_routes
from orchestrator.schemas import Plan


def make_plan(routes=(), **fields) -> Plan:
    """A Plan with the given routes; other fields default to a harmless plan."""
    fields.setdefault("companies", [])
    fields.setdefault("harmful", False)
    return Plan(routes=list(routes), **fields)


def dec(routes=("rag",)) -> Decision:
    """A Decision that runs the given routes with no calls, years or warnings."""
    return Decision(
        exit=None,
        message="",
        routes=tuple(routes),
        sql_calls=(),
        anomaly_calls=(),
        years=(),
        warnings=(),
    )


KG_ONLY_QUESTIONS = [
    "Which sector does Apple operate in?",
    "What industry is Tesla in?",
    "Which industries does NVIDIA serve?",
    "Who are Apple's competitors?",
    "Who are Apple’s suppliers?",
    "Who are the suppliers of Apple?",
    "List the vendors used by Tesla.",
    "Which vendors supply Apple?",
    "Who supplies Tesla?",
    "Is Apple supplied by Foxconn?",
    "Which companies share vendors with Apple?",
    "Do Apple and Tesla have common suppliers?",
    "Which companies use the same vendors as Apple?",
    "Name a vendor that Apple Inc. buys from.",
    "Which vendors does Tesla purchase from?",
]


@pytest.mark.parametrize("question", KG_ONLY_QUESTIONS)
def test_kg_rule_routes_to_kg(question) -> None:
    """Fails if a sector, industry, competitor or supplier/vendor relation question misses kg."""
    assert rule_routes(question) == {"kg"}


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("Which vendors did Apple pay late?", {"sql"}),
        ("How many vendors does Apple share with Tesla?", {"sql"}),
        ("How much did Apple's suppliers get paid?", {"sql"}),
        ("Which suppliers of Apple look suspicious?", {"anomaly"}),
        ("Describe the risk factors.", set()),
        ("What did Apple spend on research?", set()),
        ("Describe the vendor onboarding process.", set()),
    ],
)
def test_kg_rule_yields_to_sql_and_anomaly_rules(question, expected) -> None:
    """Fails if kg is added beside a sql or anomaly rule match, or on a question with no term."""
    assert rule_routes(question) == expected


@pytest.mark.parametrize("plan", [None, make_plan(["rag"])], ids=["no_plan", "rag_plan"])
def test_decide_kg_question_routes_rag_and_kg_only(plan) -> None:
    """Fails if a sector question does not route to rag and kg, or adds sql or anomaly calls."""
    got = decide("Which sector does Apple operate in?", plan, ["AAPL"])
    assert got == dec(routes=("rag", "kg"))


def test_decide_sql_rule_keeps_kg_out() -> None:
    """Fails if a late-payment vendor question gains kg when a sql rule matches."""
    got = decide("Which vendors did Apple pay late in 2023?", None, ["AAPL"])
    assert got.routes == ("sql",)
