"""Contract tests for atlas_kv/kg2kv.py (knowledge graph to key-value dataset)."""

import ast
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from atlas_kv import api, kg2kv
from atlas_kv.schema import Relation

SALT = "sovereignfin-kg-split-v1"
ITEM_KEYS = {"name", "description_type", "description", "Q", "A", "key_string"}


def expected_held_out(entity):
    digest = hashlib.sha256((SALT + "\x1f" + entity).encode("utf-8")).hexdigest()
    return int(digest[:8], 16) / 16**8 < 0.15


def tr(head, relation, tail):
    return SimpleNamespace(head=head, relation=relation, tail=tail)


def find_names(held, count=1):
    found = []
    i = 0
    while len(found) < count:
        name = f"Name{i} Corp"
        if expected_held_out(name) == held:
            found.append(name)
        i += 1
    return found


def test_is_held_out_matches_spec_formula():
    """Fails if the hash, the salt, the separator or the 0.15 cut-off differs from the spec."""
    names = ["Acme Inc.", "Leroy S.A.S.", "Société Générale", "", *[f"E{i}" for i in range(50)]]
    for name in names:
        assert kg2kv.is_held_out(name) is expected_held_out(name)


def test_held_out_share_is_about_fifteen_percent():
    """Fails if the split is not close to 15 percent of entities."""
    names = [f"Company number {i}" for i in range(2000)]
    share = sum(kg2kv.is_held_out(n) for n in names) / len(names)
    assert 0.12 <= share <= 0.18


def test_relation_nouns_cover_the_twelve_relations():
    """Fails if a relation of the schema has no noun entry or an extra key exists."""
    assert set(kg2kv.RELATION_NOUNS) == {r.value for r in Relation}
    assert len(kg2kv.RELATION_NOUNS) == 12


def test_kv_items_forward_and_inverse_exact_strings():
    """Fails if a key, a Q/A/key string, or the inverse item differs from the spec."""
    items = kg2kv.kv_items(tr("Acme Inc.", "supplied_by", "Leroy S.A.S."))
    assert items == [
        {
            "name": "Acme Inc.",
            "description_type": "supplier",
            "description": "Leroy S.A.S.",
            "Q": "What is the supplier of Acme Inc.?",
            "A": "The supplier of Acme Inc. is Leroy S.A.S.",
            "key_string": "the supplier of Acme Inc.",
        },
        {
            "name": "Leroy S.A.S.",
            "description_type": "customer",
            "description": "Acme Inc.",
            "Q": "What is the customer of Leroy S.A.S.?",
            "A": "The customer of Leroy S.A.S. is Acme Inc.",
            "key_string": "the customer of Leroy S.A.S.",
        },
    ]
    assert all(set(i) == ITEM_KEYS for i in items)


def test_kv_items_accepts_strenum_relation():
    """Fails if a StrEnum relation (api.Triple) is not treated like its string value."""
    t = api.Triple(
        head="Acme",
        relation=Relation.supplied_by,
        tail="Leroy",
        ticker=None,
        source="synthetic_db",
        source_id="x",
        confidence=1.0,
        extractor="t",
    )
    assert kg2kv.kv_items(t) == kg2kv.kv_items(tr("Acme", "supplied_by", "Leroy"))


def test_kv_items_symmetric_relation_has_only_forward_item():
    """Fails if a relation without an inverse noun yields a second item."""
    items = kg2kv.kv_items(tr("A", "shares_vendor_with", "B"))
    assert len(items) == 1
    assert items[0]["description_type"] == "company sharing vendors"
    assert items[0]["name"] == "A"


def test_split_items_routes_whole_triple_by_either_entity():
    """Fails if only one item of a held-out triple goes to test, or input order is lost."""
    kept1, kept2, kept3 = find_names(False, 3)
    (held,) = find_names(True)
    t_test = tr(kept1, "supplied_by", held)
    t_train_a = tr(kept2, "supplied_by", kept3)
    t_train_b = tr(kept3, "supplied_by", kept1)
    train, test = kg2kv.split_items([t_train_a, t_test, t_train_b])
    assert test == kg2kv.kv_items(t_test)
    assert train == kg2kv.kv_items(t_train_a) + kg2kv.kv_items(t_train_b)
    # head held out also goes to test
    _, test2 = kg2kv.split_items([tr(held, "supplied_by", kept1)])
    assert len(test2) == 2


def test_write_dataset_files(tmp_path):
    """Fails if file names, order, encoding, newline or split fields differ from the spec."""
    kept, kept2 = find_names(False, 2)
    (held,) = find_names(True)
    triples = [
        tr("Société Générale", "operates_in_sector", "Finance"),
        tr(kept, "supplied_by", held),
        tr(kept, "supplied_by", kept2),
    ]
    result = kg2kv.write_dataset(triples, tmp_path)
    train, test = kg2kv.split_items(triples)
    raw = (tmp_path / "sovfin_kv.json").read_bytes().decode("utf-8")
    assert "Société" in raw
    assert raw.endswith("\n")
    assert json.loads(raw) == train + test
    split = json.loads((tmp_path / "sovfin_kv_split.json").read_text(encoding="utf-8"))
    assert split == {
        "split_index": len(train),
        "train_items": len(train),
        "test_items": len(test),
        "held_out_share": 0.15,
        "salt": SALT,
    }
    assert result == split


@pytest.mark.parametrize("name", ["train_x", "my_eval", "TEST"])
def test_write_dataset_rejects_reserved_names(tmp_path, name):
    """Fails if a name holding train, val or test (any case) is accepted or leaves files."""
    with pytest.raises(ValueError):
        kg2kv.write_dataset([tr("A", "supplied_by", "B")], tmp_path, name=name)
    assert list(tmp_path.iterdir()) == []


def eval_transcript(pairs):
    """Build transcript text exactly as AtlasKV eval.py writes it."""
    return "".join(f"Model output: {a}\nTrue answer: {b}\n-------\n" for a, b in pairs)


def test_parse_transcript_pairs():
    """Fails if blocks are split wrongly, the output is not stripped or the answer is altered."""
    text = eval_transcript(
        [
            ("  The sector of A is Energy.\n", "The sector of A is Energy."),
            ("I don't know", "The sector of B is Health Care."),
        ]
    )
    assert kg2kv.parse_transcript(text) == [
        ("The sector of A is Energy.", "The sector of A is Energy."),
        ("I don't know", "The sector of B is Health Care."),
    ]


def test_parse_transcript_keeps_multiline_output():
    """Fails if a multi-line model output is cut at the first line."""
    text = eval_transcript([("line one\nline two", "ans")])
    assert kg2kv.parse_transcript(text) == [("line one\nline two", "ans")]


def test_parse_transcript_answer_is_exact_without_separator():
    """Fails if the answer holds the separator line or is stripped or trimmed."""
    text = eval_transcript([("out", "  Energy. ")])
    assert kg2kv.parse_transcript(text) == [("out", "  Energy. ")]


def test_parse_transcript_empty_text():
    """Fails if an empty transcript gives anything but an empty list."""
    assert kg2kv.parse_transcript("") == []


@pytest.mark.parametrize(
    "text",
    [
        eval_transcript([("a", "b")]) + "trailing text\n",
        "garbage\n" + eval_transcript([("a", "b")]),
        eval_transcript([("a", "b")]) + "garbage\n" + eval_transcript([("c", "d")]),
        "Model output: a\nTrue answer: b\n",
        "Model output: a\nTrue answer: b\n" + eval_transcript([("c", "d")]),
    ],
    ids=["after-last", "before-first", "between", "no-separator-last", "no-separator-middle"],
)
def test_parse_transcript_rejects_text_outside_complete_blocks(text):
    """Fails if text outside a complete block, or a block without separator, is skipped."""
    with pytest.raises(ValueError):
        kg2kv.parse_transcript(text)


def test_parse_transcript_error_names_offset():
    """Fails if the error does not name the character offset of the bad text."""
    good = eval_transcript([("a", "b")])
    with pytest.raises(ValueError, match=str(len(good))):
        kg2kv.parse_transcript(good + "garbage\n")


def test_score_perfect_model_on_eval_transcript():
    """Fails if a perfect model on an eval.py transcript does not score 1.0 everywhere."""
    answers = [f"The sector of C{i} is Energy." for i in range(3)]
    pairs = kg2kv.parse_transcript(eval_transcript([(a, a) for a in answers]))
    values = {a: {"Energy"} for a in answers}
    assert kg2kv.score(pairs, values) == {
        "n": 3,
        "exact_match": 1.0,
        "value_found": 1.0,
        "rouge_l": 1.0,
    }


def test_normalize():
    """Fails if case, whitespace runs or the final dot are not normalized."""
    assert kg2kv.normalize("  The  Sector.  ") == "the sector"


def test_exact_match():
    """Fails if case, extra spaces or a final dot make equal answers differ."""
    assert kg2kv.exact_match("The  sector of A is Energy", "the sector of a is energy.")
    assert not kg2kv.exact_match("Energy", "Health")


def test_value_found():
    """Fails if matching is case-sensitive or an empty value counts as found."""
    assert kg2kv.value_found("It is ENERGY today", "energy")
    assert not kg2kv.value_found("anything", "")
    assert not kg2kv.value_found("anything", "missing")


def test_rouge_l_values():
    """Fails if rouge_l is not the F1 of the LCS over tokens."""
    assert kg2kv.rouge_l("the cat sat", "the cat") == pytest.approx(0.8)
    assert kg2kv.rouge_l("the cat", "the cat") == 1.0
    assert kg2kv.rouge_l("a b", "c d") == 0.0
    assert kg2kv.rouge_l("", "the cat") == 0.0
    assert kg2kv.rouge_l("the cat", "") == 0.0


def test_score_means_of_mixed_pairs():
    """Fails if the means over one right and one wrong known answer are not 0.5 each."""
    right = "The sector of A is Energy."
    wrong = "The sector of B is Health Care."
    values = {right: {"Energy"}, wrong: {"Health Care"}}
    result = kg2kv.score([(right, right), ("I don't know", wrong)], values)
    assert result == {"n": 2, "exact_match": 0.5, "value_found": 0.5, "rouge_l": 0.5}


def test_score_rejects_unknown_answers_with_count_and_example():
    """Fails if an unknown answer is scored or the error lacks the count and an example."""
    known = "The sector of A is Energy."
    unknown = ["The sector of X is Utilities.", "The sector of Y is Materials."]
    pairs = [(known, known)] + [("out", u) for u in unknown]
    with pytest.raises(ValueError) as err:
        kg2kv.score(pairs, {known: {"Energy"}})
    message = str(err.value)
    assert "2" in message
    assert any(u in message for u in unknown)


def test_check_same_items_accepts_same_answers_in_order():
    """Fails if differing outputs, with the same answers in the same order, are rejected."""
    first = [("x", "a"), ("y", "b")]
    second = [("other", "a"), ("another", "b")]
    assert kg2kv.check_same_items(first, second) is None


def test_check_same_items_rejects_swapped_order():
    """Fails if equal answers in a different order are accepted."""
    with pytest.raises(ValueError):
        kg2kv.check_same_items([("x", "a"), ("y", "b")], [("x", "b"), ("y", "a")])


def test_check_same_items_rejects_different_length():
    """Fails if a shorter or longer list with the same leading answers is accepted."""
    with pytest.raises(ValueError):
        kg2kv.check_same_items([("x", "a"), ("y", "b")], [("x", "a")])
    with pytest.raises(ValueError):
        kg2kv.check_same_items([("x", "a")], [("x", "a"), ("y", "b")])


def test_score_without_pairs():
    """Fails if an empty run divides by zero or returns non-zero values."""
    assert kg2kv.score([], {}) == {"n": 0, "exact_match": 0.0, "value_found": 0.0, "rouge_l": 0.0}


def test_module_is_stdlib_only_and_python_310_syntax():
    """Fails if the module imports a third-party package or uses syntax newer than 3.10."""
    source = Path(kg2kv.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source, feature_version=(3, 10))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            tops = [a.name.split(".")[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            tops = [(node.module or "").split(".")[0]]
        else:
            continue
        for top in tops:
            assert top in sys.stdlib_module_names, top
