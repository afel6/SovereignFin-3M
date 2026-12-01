"""Decision tables: completeness, rule reduction and agreement with the routing code."""

import itertools

import pytest

from docs.report.calc import dtable
from docs.report.calc.files import CalcError, load_json
from docs.report.calc.tests.conftest import INPUTS
from orchestrator import routing

TABLES = {t["id"]: t for t in load_json(INPUTS / "decision_tables.json")["tables"]}
ROUTE_FOR_ACTION = {"sql": "sql", "anomaly": "anomaly", "kg": "kg", "rag": "rag"}


def _rules(pairs):
    return [{"when": w, "do": list(a)} for w, a in pairs]


def test_reduction_merges_pairs_that_differ_in_one_condition():
    rules = _rules([("YY", "x"), ("YN", "x"), ("NY", "y"), ("NN", "z")])
    steps, reduced = dtable.reduce(rules)
    assert [(s["left"], s["right"], s["merged"]) for s in steps] == [("YY", "YN", "Y-")]
    assert [(r["when"], r["do"]) for r in reduced] == [("Y-", ["x"]), ("NY", ["y"]), ("NN", ["z"])]


def test_reduction_runs_until_no_pair_merges():
    rules = _rules([("".join(c), "x") for c in itertools.product("YN", repeat=3)])
    steps, reduced = dtable.reduce(rules)
    assert [r["when"] for r in reduced] == ["---"]
    assert max(s["pass"] for s in steps) == 3


def test_reduced_table_expands_to_the_full_table():
    table = TABLES["DT-1"]
    _, reduced = dtable.reduce(table["rules"])
    for rule in table["rules"]:
        matches = [r["do"] for r in reduced if dtable.matches(r["when"], rule["when"])]
        assert matches and all(m == rule["do"] for m in matches), rule["when"]


def test_real_tables_reduce_to_the_expected_rules():
    _, first = dtable.reduce(TABLES["DT-1"]["rules"])
    assert [r["when"] for r in first] == ["YY-", "YN-", "NY-", "NNY", "NNN"]
    _, second = dtable.reduce(TABLES["DT-2"]["rules"])
    assert [r["when"] for r in second] == ["Y--", "NY-", "NNY", "NNN"]


@pytest.mark.parametrize("rule", TABLES["DT-1"]["rules"], ids=lambda r: r["when"])
def test_keyword_routing_table_matches_the_code(rule):
    decision = routing.decide(rule["example"], None, ("AAPL",))
    assert decision.exit is None
    assert set(decision.routes) == {ROUTE_FOR_ACTION[a] for a in rule["do"]}


def test_example_questions_meet_their_conditions():
    for rule in TABLES["DT-1"]["rules"]:
        text = rule["example"]
        folded = text.casefold()
        actual = (
            routing.rule_query(text) is not None,
            routing.ANOMALY_RULE.search(folded) is not None,
            routing.KG_RULE.search(folded) is not None,
        )
        assert "".join("Y" if c else "N" for c in actual) == rule["when"]


@pytest.mark.parametrize(
    "rules",
    [
        _rules([("YY", "x"), ("YN", "x"), ("NY", "y")]),
        _rules([("YY", "x"), ("YY", "x"), ("NY", "y"), ("NN", "y")]),
        _rules([("YY", "x"), ("Y-", "x"), ("NY", "y"), ("NN", "y")]),
        _rules([("YY", "x"), ("YN", "x"), ("NY", "y"), ("NNN", "y")]),
    ],
    ids=["missing-rule", "duplicate-rule", "dash-in-input", "wrong-length"],
)
def test_incomplete_or_bad_tables_are_refused(rules):
    table = {"id": "T", "conditions": [{"id": "C1"}, {"id": "C2"}], "rules": rules}
    with pytest.raises(CalcError):
        dtable.check_table(table)


def test_render_lists_every_rule_and_merge_step():
    text = dtable.render(dtable.analyse({"tables": [TABLES["DT-2"]]}))
    assert "| YYY |" in text
    assert "YYY + YYN → YY-" in text
    assert "| Y-- |" in text


@pytest.mark.parametrize(
    "change",
    [
        {"title": None},
        {"actions": [{"id": "sql"}]},
        {
            "conditions": [
                {**c, "cite": "orchestrator/routing.py:140"} for c in TABLES["DT-1"]["conditions"]
            ]
        },
        {"rules": [{**r, "do": "sql"} for r in TABLES["DT-1"]["rules"]]},
        {"rules": [{**r, "when": ["Y", "Y", "Y"]} for r in TABLES["DT-1"]["rules"]]},
    ],
    ids=["no-title", "action-without-text", "cite-not-a-list", "do-not-a-list", "when-a-list"],
)
def test_analyse_refuses_a_bad_table_file_in_one_line(change):
    with pytest.raises(CalcError, match="decision_tables.json"):
        dtable.analyse({"tables": [{**TABLES["DT-1"], **change}]})
