"""Tests for the rule claims of verify.py (verify_rules.py) and for the rules it copies from
the project."""

from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path

import pytest

import verify
import verify_rules
from evaluation.core import metrics as core_metrics
from evaluation.core import questions as qmod
from evaluation.core import report, scoring
from evaluation.core.questions import read_questions
from evaluation.core.runner import read_runs

# The shared constants, helpers and fixtures live in test_verify.py (the test folder has no
# package, so the module is loaded by path).
_SPEC = importlib.util.spec_from_file_location(
    "verify_test_helpers", Path(__file__).with_name("test_verify.py")
)
helpers = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(helpers)
REPO, RUNS, QUESTIONS = helpers.REPO, helpers.RUNS, helpers.QUESTIONS
QUESTIONS_TWO, QUESTIONS_HELDOUT = helpers.QUESTIONS_TWO, helpers.QUESTIONS_HELDOUT
OUTCOMES, BASE_EXPECTED = helpers.OUTCOMES, helpers.BASE_EXPECTED
ARM4 = ("system", "baseline", "system_guard_off", "system_dense")
TWO_PARTS = ("tenk_part_right", "tenk_part_cited", "erp_part_right", "erp_part_cited")
# Every claim recomputed by verify_rules.py, with its source, in table order.
RULE_SOURCES = [
    ("core.10k.numeric_questions_strict", QUESTIONS),
    *[
        (f"core.10k.{arm}.{m}", RUNS)
        for arm in ARM4
        for m in ("numeric_match_strict", "hedged", "citation_precision")
    ],
    ("core.10k.system_guard_off.citation_correct", RUNS),
    ("core.10k.system_dense.citation_correct", RUNS),
    ("core.sql_list.system.total_correct", RUNS),
    ("two_source.questions", QUESTIONS_TWO),
    *[
        (f"two_source.{arm}.{m}", RUNS)
        for arm in ("system", "baseline")
        for m in (*TWO_PARTS, "both_right_and_cited")
    ],
    ("heldout.companies", QUESTIONS_HELDOUT),
    *[
        (f"heldout.{t}", RUNS)
        for t in (
            "sql.system.numeric_match",
            "sql.system.citation_correct",
            "sql_list.system.precision",
            "sql_list.system.recall",
            "sql_list.system.total_correct",
            "anomaly.system.citation_correct",
        )
    ],
    *[
        (f"kg_recomputed.{g}.{a}.{k}", OUTCOMES)
        for g, k in (
            ("retrieval", "evidence_hit"),
            ("live", "answer_hit"),
            ("live_without_pays_late_to", "answer_hit"),
        )
        for a in ("kg_on", "kg_off")
    ],
    ("kg_recomputed.stored_flag_mismatches", OUTCOMES),
]
RULE_VALUES = {
    "core.10k.numeric_questions_strict": "75",
    "core.10k.system.numeric_match_strict": "0.920",
    "core.10k.system.hedged": "0/75",
    "core.10k.system.citation_precision": "0.720",
    "core.10k.baseline.numeric_match_strict": "0.867",
    "core.10k.baseline.hedged": "0/75",
    "core.10k.baseline.citation_precision": "0.773",
    "core.10k.system_guard_off.numeric_match_strict": "0.947",
    "core.10k.system_guard_off.hedged": "0/75",
    "core.10k.system_guard_off.citation_precision": "0.721",
    "core.10k.system_dense.numeric_match_strict": "0.920",
    "core.10k.system_dense.hedged": "0/75",
    "core.10k.system_dense.citation_precision": "0.707",
    "core.10k.system_guard_off.citation_correct": "0.925",
    "core.10k.system_dense.citation_correct": "0.867",
    "core.sql_list.system.total_correct": "3/3",
    "two_source.questions": "20",
    "two_source.system.tenk_part_right": "18/20",
    "two_source.system.tenk_part_cited": "18/20",
    "two_source.system.erp_part_right": "19/20",
    "two_source.system.erp_part_cited": "19/20",
    "two_source.system.both_right_and_cited": "16/20",
    "two_source.baseline.tenk_part_right": "16/20",
    "two_source.baseline.tenk_part_cited": "16/20",
    "two_source.baseline.erp_part_right": "0/20",
    "two_source.baseline.erp_part_cited": "0/20",
    "two_source.baseline.both_right_and_cited": "0/20",
    "heldout.companies": "15",
    "heldout.sql.system.numeric_match": "53/60",
    "heldout.sql.system.citation_correct": "61/75",
    "heldout.sql_list.system.precision": "1.000",
    "heldout.sql_list.system.recall": "0.490",
    "heldout.sql_list.system.total_correct": "5/15",
    "heldout.anomaly.system.citation_correct": "15/15",
    "kg_recomputed.retrieval.kg_on.evidence_hit": "77/93",
    "kg_recomputed.retrieval.kg_off.evidence_hit": "8/93",
    "kg_recomputed.live.kg_on.answer_hit": "17/20",
    "kg_recomputed.live.kg_off.answer_hit": "3/20",
    "kg_recomputed.live_without_pays_late_to.kg_on.answer_hit": "14/14",
    "kg_recomputed.live_without_pays_late_to.kg_off.answer_hit": "0/14",
    "kg_recomputed.stored_flag_mismatches": "0",
}
ALL_RULE_NAMES = [n for n, _ in RULE_SOURCES]
# the recomputed knowledge-graph claims have tests of their own below
RULE_NAMES = [n for n in ALL_RULE_NAMES if not n.startswith("kg_recomputed.")]
copy_inputs, run_main, claim_got = helpers.copy_inputs, helpers.run_main, helpers.claim_got
verify_output, read_csv, write_csv = helpers.verify_output, helpers.read_csv, helpers.write_csv
break_utf8 = helpers.break_utf8
core = helpers.core


# ---------------------------------------------------------------- rule claims


def test_rule_claims_table_is_unique_unlabelled_and_follows_the_base_claims() -> None:
    """RULE_CLAIMS: the listed names, expected values and sources in order, no readme or slide
    label, names unique and not among the 31 base claims; CLAIMS is the base claims, then these.

    Fails if a rule claim is missing, misnamed or re-valued, carries a docs label, or reuses a
    base name.
    """
    assert set(RULE_VALUES) == set(ALL_RULE_NAMES)
    want = [(n, RULE_VALUES[n], s) for n, s in RULE_SOURCES]
    assert [(c.name, c.expected, c.source) for c in verify.RULE_CLAIMS] == want
    assert all(c.readme is None and c.slide is None for c in verify.RULE_CLAIMS)
    names = [c.name for c in verify.RULE_CLAIMS]
    assert len(set(names)) == len(names)
    assert not set(names) & {c.name for c in verify.BASE_CLAIMS}
    assert verify.CLAIMS == verify.BASE_CLAIMS + verify.RULE_CLAIMS
    assert QUESTIONS_TWO == verify.QUESTIONS_TWO
    assert QUESTIONS_HELDOUT == verify.QUESTIONS_HELDOUT


def two_source_rule(name: str, scored: list) -> str:
    two = {t.arm: t for t in report.summarize_two_source(scored)}
    _, arm, part = name.split(".")
    if arm not in two:
        return "missing"
    t = two[arm]
    count = {
        "tenk_part_right": t.part_a_right,
        "tenk_part_cited": t.part_a_cited,
        "erp_part_right": t.part_b_right,
        "erp_part_cited": t.part_b_cited,
        "both_right_and_cited": t.overall,
    }[part]
    return f"{count}/{t.n}"


def group_rule(metric: str, g, rows: list) -> str:
    """One rule metric of one (kind, arm) group, formatted as verify prints it."""
    if metric == "numeric_match_strict":
        return f"{g.numeric_match_rate:.3f}"
    if metric == "hedged":
        return f"{g.hedged_n}/{g.numeric_n}"
    if metric == "citation_precision":
        return f"{g.citation_precision:.3f}"
    if metric == "citation_correct" and g.kind == "tenk":
        return f"{g.citation_correct_rate:.3f}"
    if metric == "citation_correct":
        return f"{sum(1 for s in rows if s.citation_correct)}/{g.n}"
    if metric == "numeric_match":
        return f"{sum(1 for s in rows if s.numeric_match)}/{g.numeric_n}"
    if metric == "total_correct":
        return f"{g.total_correct_n}/{g.list_n}"
    return f"{getattr(g, 'list_' + metric):.3f}"


def project_rule(name: str, questions: list, scored: list) -> str:
    """The project's own number for a rule claim; "missing" when the report has no rows."""
    if name == "core.10k.numeric_questions_strict":
        tenk = [q for q in questions if q.kind == "tenk"]
        return str(sum(1 for q in tenk if qmod.gold_number(q.gold_answer) is not None))
    if name == "two_source.questions":
        return str(sum(1 for q in questions if q.kind == "two_source"))
    if name == "heldout.companies":
        return str(len({q.ticker for q in questions if q.kind.startswith("heldout")}))
    parts = name.split(".")
    if parts[0] == "two_source":
        return two_source_rule(name, scored)
    kinds = {"10k": "tenk", "sql_list": "sql", "sql": "sql", "anomaly": "anomaly"}
    kind = kinds[parts[1]]
    if parts[0] == "heldout":
        kind = "heldout_" + kind
    groups = {(g.kind, g.arm): g for g in report.summarize(scored)}
    if (kind, parts[2]) not in groups:
        return "missing"
    rows = [s for s in scored if (s.kind, s.arm) == (kind, parts[2])]
    return group_rule(parts[3], groups[kind, parts[2]], rows)


@pytest.fixture(scope="module")
def committed_rule() -> dict[str, str]:
    return claim_got(verify_output(verify.ROOT))


@pytest.fixture(scope="module")
def committed_sets(core) -> tuple[list, list]:
    """Every committed question file and the runs rows scored against them, as the report does."""
    extra = read_questions(REPO / QUESTIONS_TWO) + read_questions(REPO / QUESTIONS_HELDOUT)
    questions = core[0] + extra
    return questions, report.score_all(questions, core[1])


@pytest.mark.parametrize("name", RULE_NAMES)
def test_rule_value_on_committed_rows_equals_project_report(
    committed_rule, committed_sets, name: str
) -> None:
    """Every rule value on the committed files equals evaluation.core.report's own number
    (strict numeric match .3f, hedged k/n, citation precision .3f, list total k/n, counts).

    Fails if verify scores strict golds, hedges, citation precision or list totals differently
    from the project, or prints a value where the files hold no row.
    """
    want = project_rule(name, *committed_sets)
    assert committed_rule[name] == want


def test_committed_rule_values_are_real_for_every_arm_and_set(committed_rule) -> None:
    """The committed rows cover every arm and set: each rule claim carries a number.

    Fails if verify answered "missing", "unreadable" or "nan" for committed rows (a vacuous
    match with the project).
    """
    assert committed_rule["two_source.questions"] == "20"
    assert committed_rule["heldout.companies"] == "15"
    for name in ALL_RULE_NAMES:
        assert committed_rule[name] not in ("missing", "unreadable", "nan"), name


def test_rule_missing_question_file_prints_missing_and_base_claims_pass(tmp_path, capsys) -> None:
    """A rule claim whose question file is absent FAILs with got=missing, exit 1; the 31 base
    claims still pass.

    Fails if a missing file is a traceback, "unreadable", a count of 0, or a base claim fails.
    """
    root = copy_inputs(tmp_path)
    (root / QUESTIONS_TWO).unlink()
    (root / QUESTIONS_HELDOUT).unlink()
    code, lines, out = run_main(root, capsys)
    got = claim_got(out)
    assert code == 1
    assert got["two_source.questions"] == "missing"
    assert got["heldout.companies"] == "missing"
    assert all(lines[c[0]].startswith("PASS ") for c in BASE_EXPECTED)


def bad_header(path: Path) -> None:
    lines = path.read_text(encoding="utf-8").splitlines()
    path.write_text("\n".join(["only_one", *lines[1:]]) + "\n", encoding="utf-8")


def short_row(path: Path) -> None:
    first = read_csv(path)[0]
    with path.open("a", encoding="utf-8", newline="") as handle:
        handle.write(f"{first['id']},{first['kind']}\n")


@pytest.mark.parametrize(
    ("rel", "damage", "name"),
    [
        (QUESTIONS_TWO, bad_header, "two_source.questions"),
        (QUESTIONS_HELDOUT, break_utf8, "heldout.companies"),
        (QUESTIONS, bad_header, "core.10k.numeric_questions_strict"),
    ],
    ids=["two-source-header", "heldout-bad-utf8", "core-questions-header"],
)
def test_rule_damaged_question_file_prints_unreadable_and_base_claims_pass(
    tmp_path, capsys, rel, damage, name
) -> None:
    """A damaged question file (bad header, bad bytes) makes its rule claim got=unreadable
    without a traceback, exit 1; damage to QUESTIONS_TWO / QUESTIONS_HELDOUT leaves the 31 base
    claims passing.

    Fails if damage escapes as an exception, is read as a value, or fails a base claim it
    cannot touch.
    """
    root = copy_inputs(tmp_path)
    damage(root / rel)
    code, lines, out = run_main(root, capsys)
    assert claim_got(out)[name] == "unreadable"
    assert code == 1
    if rel != QUESTIONS:
        assert all(lines[c[0]].startswith("PASS ") for c in BASE_EXPECTED)


def test_rule_unreadable_runs_file_marks_every_runs_claim_unreadable(tmp_path, capsys) -> None:
    """A runs.csv row with missing fields makes every rule claim read from it unreadable.

    Fails if a damaged runs file still yields numbers or crashes the rule lines.
    """
    root = copy_inputs(tmp_path)
    short_row(root / RUNS)
    _, _, out = run_main(root, capsys)
    got = claim_got(out)
    for name, source in RULE_SOURCES:
        if source == RUNS:
            assert got[name] == "unreadable", name


def test_rule_with_no_row_for_the_arm_says_missing(tmp_path, capsys) -> None:
    """No runs row for an arm or set yet gives got=missing (not 0/0, nan or unreadable).

    Fails if verify prints a number or another word when no row exists.
    """
    root = copy_inputs(tmp_path)
    keep = [r for r in read_csv(root / RUNS) if r["arm"] == "system"]
    write_csv(root / RUNS, keep)
    _, _, out = run_main(root, capsys)
    got = claim_got(out)
    for name in ("core.10k.baseline.hedged", "core.10k.baseline.citation_precision"):
        assert got[name] == "missing", name
    for name, source in RULE_SOURCES:
        if name.startswith("two_source.baseline.") and source == RUNS:
            assert got[name] == "missing", name


# ------------------------------------------------- crafted rows for the new arms and sets

STRAY_HEDGE = " There are conflicting figures: 987654321% and $987654321 and 987654321."
RUN_FILL = {"route": "rag", "warnings": "", "latency_ms": "1000", "backoff_429_ms": "0"}
LIST_STATEMENTS = ("Showing 1 of {t} rows.", "{t} rows.", "{t_more} rows.")
VARIANTS = 6


def join(ids) -> str:
    return ";".join(ids)


def craft_row(template: dict[str, str], q, arm: str, v: int) -> dict[str, str]:
    """One crafted run row; v picks right, hedged, wrong, uncited, not found or error."""
    two = q.kind == "two_source"
    text = q.gold_answer + (" " + q.part_b_answer if two and v in (0, 3, 4) else "")
    ids = list(q.gold_ids) + (list(q.part_b_ids) if two else [])
    late = q.kind == "heldout_sql" and all(i.startswith("late_payments:") for i in q.gold_ids)
    if late:
        total = len(q.gold_ids)
        said = LIST_STATEMENTS[v % 3].format(t=total, t_more=total + 1)
        text = f"{said} {text}"
        ids = list(q.gold_ids)[: 1 + v % 2] + [f"late_payments:{q.ticker}:header"]
    cited, outcome, error = join(ids), "answered", ""
    if v == 1:
        text += STRAY_HEDGE
    elif v == 2:
        text = q.part_b_answer if two else "The figure is 424242 [1]"
        cited = join(ids[:1])
    elif v == 3:
        cited = join([*ids[:1], f"late_payments:{q.ticker}:not-gold"]) if late else "unrelated-id"
    elif v == 4:
        text, cited, outcome = "", "", "not_found"
    elif v == 5:
        text, outcome, error = "", "error", "timeout"
    row = {**template, **RUN_FILL, "id": q.id, "kind": q.kind, "arm": arm}
    return {**row, "outcome": outcome, "error": error, "answer": text, "cited_ids": cited}


def crafted_rows(questions: list, template: dict[str, str]) -> list[dict[str, str]]:
    plan = [
        ("system_guard_off", "tenk"),
        ("system_dense", "tenk"),
        ("system", "two_source"),
        ("baseline", "two_source"),
        ("system", "heldout_sql"),
        ("system", "heldout_anomaly"),
    ]
    rows = []
    for offset, (arm, kind) in enumerate(plan):
        for i, q in enumerate(q for q in questions if q.kind == kind):
            rows.append(craft_row(template, q, arm, (i + offset) % VARIANTS))
    return rows


@pytest.fixture(scope="module")
def crafted(tmp_path_factory):
    """verify's rule values over a copy of the inputs with crafted rows for the new arms and
    sets, with the project's questions and scored rows from the same files."""
    root = copy_inputs(tmp_path_factory.mktemp("crafted"))
    try:
        files = [root / QUESTIONS, root / QUESTIONS_TWO, root / QUESTIONS_HELDOUT]
        questions = qmod.read_question_files(files)
        runs = read_csv(root / RUNS)
        write_csv(root / RUNS, [*runs, *crafted_rows(questions, runs[0])])
        scored = report.score_all(questions, read_runs(root / RUNS))
        yield claim_got(verify_output(root)), questions, scored
    finally:
        shutil.rmtree(root, ignore_errors=True)


@pytest.mark.parametrize("name", RULE_NAMES)
def test_rule_value_with_new_arms_and_sets_equals_project_report(crafted, name: str) -> None:
    """With rows for system_guard_off, system_dense, two-source and held-out questions, each
    rule value equals the project report's number computed from the same files.

    Fails if verify's two-source parts, held-out totals, list precision/recall or new-arm rates
    differ from report.score_all / summarize / summarize_two_source.
    """
    got, questions, scored = crafted
    want = project_rule(name, questions, scored)
    assert want != "missing"
    assert got[name] == want


def test_crafted_rows_exercise_hedges_matches_and_lists(crafted) -> None:
    """The crafted rows give non-trivial values (guards against comparing two zeros).

    Fails if the crafted data stops exercising hedges, matches, two-source successes or lists.
    """
    got = crafted[0]
    assert not got["core.10k.system_guard_off.hedged"].startswith("0/")
    assert got["core.10k.system_dense.numeric_match_strict"] not in ("0.000", "1.000")
    assert not got["two_source.system.both_right_and_cited"].startswith("0/")
    assert not got["heldout.sql_list.system.total_correct"].startswith("0/")
    assert got["heldout.sql_list.system.precision"] not in ("0.000", "1.000")


# ------------------------------------------------- verify's rules equal the project's

STRICT_STRINGS = [
    "On page S-1",
    "2033-34 season",
    "$1.2 billion",
    "Net sales were $5 million in 2023 [1]",
    "12 percent and 13 percent",
    "Alphabet Inc. has 59 vendors.",
    "Invoice A1 was 5",
    "Revenue of 1,234 million",
    "In 2023",
    "word " * 25 + "7",
    "",
]


@pytest.mark.parametrize("text", STRICT_STRINGS)
def test_strict_gold_equals_questions_gold_number(text: str) -> None:
    """strict_gold = questions.gold_number (identifier answers have no gold, years skipped,
    20-word rule). Fails if the identifier rule, year rule or word limit is missing from verify."""
    assert verify_rules.strict_gold(text) == qmod.gold_number(text)


def test_strict_gold_is_none_for_identifier_answers() -> None:
    """Identifier answers ("On page S-1", "2033-34 season") have no strict gold.

    Fails if verify keeps the page number or the season years as a gold.
    """
    assert verify_rules.strict_gold("On page S-1") is None
    assert verify_rules.strict_gold("2033-34 season") is None


HEDGE_CASES = [
    ("There are conflicting figures: $5 million and $7 million", 5e6, ()),
    ("There are conflicting figures: $5 million and $7 million", 5e6, (7e6,)),
    ("Sales were $5 million, or $7 million", 5e6, ()),
    ("One source says $5 million, another source says 12%", 5e6, ()),
    ("One source says $5 million, another says $7 million [1]", 5e6, ()),
    ("Conflicting values: 5% and 8%", 5.0, ()),
    ("Conflicting values: $5 million and 2023", 5e6, ()),
    ("Conflicting values: 5 million and 5.02 million", 5e6, ()),
]


@pytest.mark.parametrize(("text", "gold", "others"), HEDGE_CASES)
def test_hedged_equals_project_metrics(text: str, gold: float, others: tuple) -> None:
    """hedged = evaluation.core.metrics.hedged: cue needed, same-unit conflicting number, others
    and years ignored. Fails if the cue, unit or 'others' rule differs."""
    assert verify_rules.hedged(text, gold, others) == core_metrics.hedged(text, gold, others)


def test_hedged_cue_and_others_decide() -> None:
    """A conflicting same-unit figure after a cue is a hedge; the other part's figure
    given as `others` is not; no cue is no hedge.

    Fails if verify ignores the cue or the others argument.
    """
    cue = "There are conflicting figures: $5 million and $7 million"
    assert verify_rules.hedged(cue, 5e6) is True
    assert verify_rules.hedged(cue, 5e6, (7e6,)) is False
    assert verify_rules.hedged("Sales were $5 million or $7 million", 5e6) is False


LIST_GOLD = 40
LIST_CASES = [
    ("late_payments for X: 10 rows, and 40 vendors elsewhere", [10], False),
    ("Showing 10 of 40 rows", [40], True),
    ("SHOWING 10 OF 40 ROWS", [40], True),
    ("Showing 10 of 40 rows; 40 rows in all", [40, 40], True),
    ("5 rows shown. Showing 10 of 40 rows", [40, 5], False),
    ("1,234 rows", [1234], False),
    ("There are 40 Rows", [40], True),
    ("no total stated", [], False),
]


@pytest.mark.parametrize(("text", "totals", "total_ok"), LIST_CASES)
def test_list_totals_follow_the_stated_rows_rule(text: str, totals: list, total_ok: bool) -> None:
    """Stated totals = every "showing X of T rows" T, then other "T rows" (commas
    dropped, any case); total_correct only when all equal the gold total. A stray 40 outside a
    "rows" phrase is not a stated total. verify equals scoring's own score on the same row.

    Fails if verify reads the stray number, is case-sensitive, mixes up the order, or accepts an
    answer with a wrong stated total.
    """
    gold_ids = tuple(f"late_payments:X:{i}" for i in range(LIST_GOLD))
    question = qmod.Question("held-late-X", "heldout_sql", "q", "X", "g", None, gold_ids, "s", "d")
    cited = join(gold_ids[:3])
    row = {**RUN_FILL, "outcome": "answered", "error": "", "answer": text, "cited_ids": cited}
    q_dict = {
        "kind": "heldout_sql",
        "gold_answer": "g",
        "gold_number": "",
        "gold_ids": join(gold_ids),
    }
    assert verify_rules.stated_totals(text) == totals
    assert verify_rules.score_row(q_dict, row).total_ok is total_ok
    assert scoring.score(question, {**row, "id": "x", "arm": "system"}).total_correct is total_ok


QUANTITY_STRINGS = [
    "paid on 2023-10-18",
    "INV-000447 for 25431.38",
    "On page S-1",
    "the IQ8 plan",
    "10-K of 2023",
    "down -5 points",
    "$1,289,636 and 25% and 18 percent [1]",
    "$1.2 billion in 2023",
    "",
]


@pytest.mark.parametrize("text", QUANTITY_STRINGS)
def test_quantities_equal_project_metrics(text: str) -> None:
    """quantities and quantity_match = evaluation.core.metrics: a number inside a date, an
    invoice number, S-1, IQ8 or 10-K is no quantity. Fails if a context rule differs."""
    assert verify_rules.quantities(text) == [
        verify_rules.Num(n.value, n.is_year, n.unit) for n in core_metrics.quantities(text)
    ]
    for gold in (18.0, 5.0, 25431.38, 1.0):
        assert verify_rules.quantity_match(text, gold) == core_metrics.quantity_match(text, gold)


# ---------------------------------------------------------------- recomputed knowledge graph

KG_OUTCOMES = helpers.OUTCOMES
KG_NAMES = [n for n in ALL_RULE_NAMES if n.startswith("kg_recomputed.")]


def _kg_scoring():
    from evaluation.kg import scoring as kg_scoring

    return kg_scoring


def kg_rec(source: str, name: str, ticker: str | None, text: str) -> dict:
    return {"source": source, "name": name, "ticker": ticker, "text": text}


def kg_line(level: str, arm: str, **over) -> dict:
    """One outcome line; evidence, citations and gold default to the supplied_by case."""
    fact = kg_rec("kg", "supplied_by", None, "Intuit Inc. supplied_by Acme")
    base = {
        "level": level,
        "arm": arm,
        "question_id": "q",
        "relation": "supplied_by",
        "outcome": "answered",
        "error": None,
        "answer": "Acme",
        "head": "Intuit Inc.",
        "ticker": "INTU",
        "gold": ["Acme"],
        "evidence": [fact],
        "cited": [fact],
    }
    return {**base, **over}


def kg_finish(line: dict) -> dict:
    """Add the four parallel citation lists and the stored flags the project's scoring gives."""
    ks = _kg_scoring()
    cited = line.pop("cited")
    row = {
        **line,
        "citations": [
            f"{c['name']}:x" if c["source"] == "sql" else f"{c['source']}:{c['name']}"
            for c in cited
        ],
        "citation_sources": [c["source"] for c in cited],
        "citation_tickers": [c["ticker"] for c in cited],
        "citation_texts": [c["text"] for c in cited],
    }
    asked = ks.Asked(row["relation"], row["head"], row["ticker"], tuple(row["gold"]))
    ev = [ks.Record(**e) for e in row["evidence"]]
    ci = [ks.Record(**c) for c in cited]
    flags = {}
    for lenient, tag in ((False, ""), (True, "lenient_")):
        hit = ks.evidence_hit(asked, ev, lenient) and row["error"] is None
        ans = ks.answer_hit(asked, row["outcome"], row["answer"], ci, lenient)
        flags |= {f"{tag}evidence_hit": hit, f"{tag}answer_hit": ans and row["error"] is None}
    return {**row, **flags}


KG_SECTOR_REC = kg_rec("rag", "ctx1", "ABBV", "a biopharmaceutical company")
KG_LINES = [
    kg_line("live", "kg_on"),  # kg fact answers: both hit
    kg_line(  # an sql record not in SQL_ANSWERS answers nothing
        "live",
        "kg_on",
        evidence=[kg_rec("sql", "other", "INTU", "Acme")],
        cited=[kg_rec("sql", "other", "INTU", "Acme")],
    ),  # fmt: skip
    kg_line(  # rag sector passage: only the lenient words hit
        "live",
        "kg_on",
        relation="operates_in_sector",
        head="AbbVie Inc.",
        ticker="ABBV",
        gold=["Health Care"],
        answer="It is a biopharmaceutical firm",
        evidence=[KG_SECTOR_REC],
        cited=[KG_SECTOR_REC],
    ),  # fmt: skip
    kg_line("live", "kg_on", cited=[]),  # evidence holds it, nothing cited
    kg_line("live", "kg_on", outcome="error", error="boom", answer=""),
    kg_line(  # pays_late_to through an sql record
        "live",
        "kg_on",
        relation="pays_late_to",
        evidence=[kg_rec("sql", "late_payments", "INTU", "Acme")],
        cited=[kg_rec("sql", "late_payments", "INTU", "Acme")],
    ),  # fmt: skip
    kg_line("live", "kg_off"),
    kg_line("live", "kg_off", cited=[]),
    kg_line("retrieval", "kg_on"),
    kg_line("retrieval", "kg_on", cited=[]),
    kg_line("retrieval", "kg_on", evidence=[kg_rec("sql", "other", "INTU", "Acme")], cited=[]),
    kg_line("retrieval", "kg_off", evidence=[], cited=[]),
]


def write_kg(root: Path, lines: list[dict]) -> None:
    import json

    path = root / KG_OUTCOMES
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")


def test_verify_copies_equal_the_project_scoring_tables() -> None:
    """SQL_ANSWERS and SECTOR_WORDS are copies of evaluation.kg.scoring's. Fails on drift."""
    ks = _kg_scoring()
    assert verify_rules.SQL_ANSWERS == ks.SQL_ANSWERS
    assert verify_rules.SECTOR_WORDS == ks.SECTOR_WORDS


def test_recomputed_flags_equal_the_project_scoring_and_counts_follow_the_contract(
    tmp_path,
) -> None:
    """Each non-error flag equals evaluation.kg.scoring's; an errored line is all False; the
    claim counts are the ones counted by hand from the crafted lines (errored lines stay in n)."""
    lines = [kg_finish(dict(line)) for line in KG_LINES]
    for line in lines:
        want = {k: line[k] for k in verify_rules.KG_FLAGS}
        if line["error"] is not None:
            want = dict.fromkeys(verify_rules.KG_FLAGS, False)
        assert verify_rules.recompute_flags(line) == want
    assert lines[2]["lenient_answer_hit"] and not lines[2]["answer_hit"]
    assert lines[3]["evidence_hit"] and not lines[3]["answer_hit"]
    write_kg(tmp_path, lines)
    got = verify.rule_values(tmp_path)
    assert {n: got[n] for n in KG_NAMES} == {
        "kg_recomputed.retrieval.kg_on.evidence_hit": "2/3",
        "kg_recomputed.retrieval.kg_off.evidence_hit": "0/1",
        "kg_recomputed.live.kg_on.answer_hit": "2/6",
        "kg_recomputed.live.kg_off.answer_hit": "1/2",
        "kg_recomputed.live_without_pays_late_to.kg_on.answer_hit": "1/5",
        "kg_recomputed.live_without_pays_late_to.kg_off.answer_hit": "1/2",
        "kg_recomputed.stored_flag_mismatches": "0",
    }


def test_stored_answer_hit_not_backed_by_cited_text_counts_as_a_mismatch(tmp_path) -> None:
    """A stored answer_hit True whose cited text lacks the gold: one mismatch."""
    stale = kg_rec("kg", "supplied_by", None, "Intuit Inc. supplied_by Other")
    bad = kg_finish(kg_line("live", "kg_on", cited=[stale]))
    assert bad["answer_hit"] is False
    write_kg(tmp_path, [{**bad, "answer_hit": True}, kg_finish(kg_line("live", "kg_on"))])
    got = verify.rule_values(tmp_path)
    assert got["kg_recomputed.stored_flag_mismatches"] == "1"
    assert got["kg_recomputed.live.kg_on.answer_hit"] == "1/2"


def test_recomputed_claims_missing_file_and_damaged_line(tmp_path, capsys) -> None:
    """No outcomes file: got=missing for all 7, exit 1; a non-JSON line, a line without a
    level or one with a wrong type: got=unreadable, exit 1, never a traceback."""
    root = copy_inputs(tmp_path / "a")
    (root / KG_OUTCOMES).unlink()
    code, _, out = run_main(root, capsys)
    assert code == 1
    assert {claim_got(out)[n] for n in KG_NAMES} == {"missing"}
    assert len(KG_NAMES) == 7
    for text in (
        "not json\n",
        '{"arm": "kg_on"}\n',
        '{"level": "live", "arm": "kg_on", '
        '"relation": "supplied_by", "error": null, "evidence": 5, "gold": ["a"], '
        '"head": "h", "ticker": null}\n',
    ):
        (root / KG_OUTCOMES).write_text(text, encoding="utf-8")
        code, _, out = run_main(root, capsys)
        assert code == 1
        assert {claim_got(out)[n] for n in KG_NAMES} == {"unreadable"}
