"""harness.sample: which questions a live run asks, and in what order."""

import random

import pytest

from evaluation.kg import harness
from evaluation.kg.questions import TEMPLATES, KGQuestion, template_index

COMPANIES = 8
RELATIONS = tuple(TEMPLATES)
DROPPED = ("T7", "pays_late_to")  # the last group in the spec's group order


def synthetic() -> list[KGQuestion]:
    """8 companies x 4 relations minus one group, 3 rewordings each (31 groups, 93 questions)."""
    return [
        KGQuestion(f"{r}:T{c}:{i}", r, f"Co{c}", f"T{c}", f"{r} {c} {i}", ("g",))
        for c in range(COMPANIES)
        for r in RELATIONS
        if (f"T{c}", r) != DROPPED
        for i in range(3)
    ]


def _group(q: KGQuestion) -> tuple[str, str]:
    return (q.head, q.relation)


@pytest.mark.parametrize(("n", "companies", "relations"), [(4, 4, 4), (8, 8, None)])
def test_sample_first_groups_spread_over_companies_and_relations(n, companies, relations) -> None:
    """Fails if sample takes id order (2 companies at n=4) or a company-major order."""
    got = harness.sample(synthetic(), n)
    assert len(got) == n
    assert len({q.head for q in got}) == companies
    if relations:
        assert len({q.relation for q in got}) == relations


def test_sample_twenty_covers_every_company_and_twenty_groups() -> None:
    """Fails if n=20 is relation-major (no shares_vendor_with) or company-major (5 companies)."""
    got = harness.sample(synthetic(), 20)
    assert len({_group(q) for q in got}) == 20
    assert len({q.head for q in got}) == COMPANIES
    assert len({q.relation for q in got}) == len(RELATIONS)


def test_sample_gives_every_group_one_rewording_before_any_group_a_second() -> None:
    """Fails if a second rewording of a group comes before every group has had one."""
    items = synthetic()
    first_pass = harness.sample(items, 31)
    assert sorted(_group(q) for q in first_pass) == sorted({_group(q) for q in items})
    assert len({template_index(q.id) for q in first_pass}) > 1  # not all rewording 0
    assert sorted(q.id for q in harness.sample(items, 93)) == sorted(q.id for q in items)
    assert len(harness.sample(items, 93)) == 93


def test_sample_ignores_input_order_and_nonpositive_n() -> None:
    """Fails if the result depends on the input order or n <= 0 returns anything."""
    items = synthetic()
    shuffled = list(items)
    random.Random(1).shuffle(shuffled)
    assert harness.sample(shuffled, 20) == harness.sample(items, 20)
    assert harness.sample(items, 0) == []
    assert harness.sample(items, -1) == []
