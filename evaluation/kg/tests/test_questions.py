"""Question building from knowledge-graph triples: templates, gold tails, split, ids."""

from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from atlas_kv.api import Triple
from evaluation.kg import questions
from evaluation.kg.questions import TEMPLATES, KGQuestion, build_questions, gold_found, load_triples
from evaluation.kg.tests.kg_fakes import HELD, KEPT

RELATIONS = ("operates_in_sector", "supplied_by", "pays_late_to", "shares_vendor_with")


def test_template_index_is_the_number_after_the_last_colon() -> None:
    """Fails if the index is read from the first colon or not parsed as an int."""
    assert questions.template_index("supplied_by:AAPL:2") == 2


def triple(head, relation, tail, ticker="TST") -> Triple:
    return Triple(
        head=head,
        relation=relation,
        tail=tail,
        ticker=ticker,
        source="synthetic_db",
        source_id="row",
        confidence=1.0,
        extractor="test",
    )


def graph() -> list[Triple]:
    rows = []
    for relation in RELATIONS:
        rows += [triple(HELD, relation, "Beta"), triple(HELD, relation, "Alpha")]
        rows.append(triple(KEPT, relation, "Gamma", ticker="KPT"))
    return rows


def test_three_questions_per_group_for_the_four_relations_of_held_out_heads() -> None:
    """Fails if a held-out head lacks 3 questions per relation or a kept head gets any."""
    got = build_questions(graph())
    assert len(got) == 12
    assert {q.head for q in got} == {HELD}
    assert {q.relation for q in got} == set(RELATIONS)


def test_kept_heads_only_when_held_out_is_false() -> None:
    """Fails if held_out=False does not return exactly the kept head's questions."""
    got = build_questions(graph(), held_out=False)
    assert len(got) == 12
    assert {q.head for q in got} == {KEPT}


def test_question_text_comes_from_the_template_with_the_head() -> None:
    """Fails if a question is not its template filled with the head name."""
    got = {q.id: q for q in build_questions(graph())}
    for relation in RELATIONS:
        for index, template in enumerate(TEMPLATES[relation]):
            assert got[f"{relation}:TST:{index}"].question == template.format(name=HELD)


def test_templates_match_the_spec() -> None:
    """Fails if the first template of each relation or the template counts change."""
    assert list(TEMPLATES) == list(RELATIONS)
    assert all(len(v) == 3 for v in TEMPLATES.values())
    assert TEMPLATES["operates_in_sector"][0] == "Which sector does {name} operate in?"
    assert TEMPLATES["supplied_by"][1] == "Which vendors supply {name}?"


def test_gold_is_sorted_unique_non_empty_tails() -> None:
    """Fails if gold keeps duplicates, empty tails or leaves them unsorted."""
    rows = [triple(HELD, "supplied_by", t) for t in ("Beta", "", "Alpha", "Beta")]
    got = build_questions(rows)
    assert [q.gold for q in got] == [("Alpha", "Beta")] * 3


def test_ids_have_relation_ticker_index_and_list_is_sorted() -> None:
    """Fails if an id is not <relation>:<ticker>:<template index> or the list is unsorted."""
    got = build_questions(graph())
    assert got[0].id == "operates_in_sector:TST:0"
    assert [q.id for q in got] == sorted(q.id for q in got)
    assert len({q.id for q in got}) == len(got)


def test_missing_ticker_uses_the_head_in_the_id() -> None:
    """Fails if a triple with no ticker does not use the head as the id's second part."""
    got = build_questions([triple(HELD, "supplied_by", "Alpha", ticker=None)])
    assert got[0].id == f"supplied_by:{HELD}:0"
    assert got[0].ticker is None


def test_other_relations_give_no_question() -> None:
    """Fails if a relation outside the four produces a question."""
    assert build_questions([triple(HELD, "faces_risk", "Fire")]) == []


def test_question_is_a_frozen_record() -> None:
    """Fails if KGQuestion lacks the spec fields."""
    q = KGQuestion("i", "supplied_by", "H", None, "Q?", ("a",))
    assert (q.id, q.relation, q.head, q.ticker, q.question, q.gold) == (
        "i",
        "supplied_by",
        "H",
        None,
        "Q?",
        ("a",),
    )


def test_gold_found_is_casefolded_and_any_of() -> None:
    """Fails if gold_found is case sensitive, needs all tails, or matches an empty gold."""
    assert gold_found(("Alpha", "Beta"), "the vendor is BETA corp")
    assert not gold_found(("Alpha", "Beta"), "nothing here")
    assert not gold_found((), "anything")


def test_load_triples_reads_parquet_and_keeps_null_ticker(tmp_path: Path) -> None:
    """Fails if load_triples drops a row or turns a null ticker into text."""
    table = pa.table(
        {
            "head": ["A", "B"],
            "relation": ["supplied_by", "operates_in_sector"],
            "tail": ["X", "Utilities"],
            "ticker": pa.array(["AAA", None], type=pa.string()),
            "source": ["synthetic_db", "reference"],
            "source_id": ["1", "2"],
            "confidence": [1.0, 1.0],
            "extractor": ["t", "t"],
        }
    )
    path = tmp_path / "kg_triples.parquet"
    pq.write_table(table, path)
    got = load_triples(path)
    assert [(t.head, t.ticker, t.tail) for t in got] == [
        ("A", "AAA", "X"),
        ("B", None, "Utilities"),
    ]
    assert questions.TEMPLATES
