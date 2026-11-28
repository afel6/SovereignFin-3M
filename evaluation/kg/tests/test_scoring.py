"""Hit rules: a gold value counts only when an answering record for the asked company holds it."""

import dataclasses

import pytest

from evaluation.kg import harness, scoring
from evaluation.kg.scoring import Asked, Record

HEALTH = "Health Care"
SECTOR_ASK = Asked("operates_in_sector", "Apple Inc.", "AAPL", (HEALTH,))
LATE_ASK = Asked("pays_late_to", "Apple Inc.", "AAPL", ("Acme Corp",))
ARMS = ["kg_on", "kg_off"]


def sql(name: str, ticker: str | None, text: str) -> Record:
    return Record("sql", name, ticker, text)


def rag(ticker: str | None, text: str) -> Record:
    return Record("rag", "0f3a9c1d2e4b5a69", ticker, text)


def kg(text: str) -> Record:
    return Record("kg", "operates_in_sector", None, text)


def recorded(
    relation: str,
    head: str,
    ticker: str,
    gold: tuple[str, ...],
    cites: list[tuple[str, str, str | None, str]],
    answer: str,
    config: str = "kg_on",
    outcome: str = "answered",
    error: str | None = None,
) -> harness.Outcome:
    """An ask as the outcomes file stores it: cites are (id, source, ticker, text)."""
    base = harness.Outcome(
        question_id=f"{relation}:{ticker}:0",
        relation=relation,
        config=config,
        outcome=outcome,
        route=("rag",),
        evidence_hit=False,
        answer_hit=False,
        error=error,
        citations=tuple(c[0] for c in cites),
        answer=answer,
        citation_texts=tuple(c[3] for c in cites),
        head=head,
        ticker=ticker,
        gold=gold,
        citation_sources=tuple(c[1] for c in cites),
        citation_tickers=tuple(c[2] for c in cites),
    )
    return harness.rescored(dataclasses.replace(base, evidence=tuple(harness.cited_records(base))))


def flags(o: harness.Outcome) -> tuple[bool, bool, bool, bool]:
    return o.evidence_hit, o.answer_hit, o.lenient_evidence_hit, o.lenient_answer_hit


# ---- real recorded asks -------------------------------------------------------------------------


@pytest.mark.parametrize("config", ARMS)
def test_vendor_payments_rows_never_answer_pays_late_to(config) -> None:
    """Catches an implementation that accepts any cited SQL row of the company (S1 SQL_ANSWERS),
    so the vendor the company pays on time-or-late counts as 'pays late to'."""
    cites = [
        (
            "vendor_payments:AZO:header",
            "sql",
            "AZO",
            "vendor_payments for AZO, invoices any to any: 10 rows",
        ),
        (
            "vendor_payments:AZO:297",
            "sql",
            "AZO",
            "vendor_id=297; vendor_name=Howell, Cohen and Cruz; category=raw_materials; "
            "country=US; txn_count=183; total_amount=5153324.85",
        ),
        (
            "vendor_payments:AZO:684",
            "sql",
            "AZO",
            "vendor_id=684; vendor_name=Nunez Ltd; category=services; country=US; txn_count=90",
        ),
    ]
    got = recorded(
        "pays_late_to",
        "AutoZone Inc.",
        "AZO",
        ("Nunez Ltd",),
        cites,
        "Results from the synthetic ERP data. vendor_name=Nunez Ltd [1].",
        config,
    )
    assert flags(got) == (False, False, False, False)


@pytest.mark.parametrize("config", ARMS)
@pytest.mark.parametrize(
    ("ticker", "vendor_id", "vendor"),
    [("PG", 674, "Cox Group"), ("HD", 136, "Guillot"), ("ABBV", 386, "Smith-Lambert")],
)
def test_late_payments_rows_answer_pays_late_to(ticker, vendor_id, vendor, config) -> None:
    """Catches an implementation that takes the whole citation id ('late_payments:PG:674') as the
    query name, or drops late_payments from the answering queries: the hit would be lost."""
    cites = [
        (
            f"late_payments:{ticker}:header",
            "sql",
            ticker,
            f"late_payments for {ticker}, invoices any to any: 3 rows",
        ),
        (
            f"late_payments:{ticker}:{vendor_id}",
            "sql",
            ticker,
            f"ticker={ticker}; vendor_id={vendor_id}; vendor_name={vendor}; late_count=14",
        ),
    ]
    got = recorded(
        "pays_late_to",
        "Company",
        ticker,
        (vendor,),
        cites,
        f"ticker={ticker}; vendor_name={vendor}; late_count=14 [1].",
        config,
    )
    assert flags(got) == (True, True, True, True)


@pytest.mark.parametrize(
    ("ticker", "head", "gold", "word", "text", "answer"),
    [
        (
            "ABBV",
            "AbbVie Inc.",
            HEALTH,
            "biopharmaceutical",
            "AbbVie is a global, diversified research-based biopharmaceutical company.",
            "AbbVie Inc. operates in the biopharmaceutical sector.",
        ),
        (
            "V",
            "Visa Inc.",
            "Financials",
            "payments",
            "Visa is a global payments technology company that facilitates commerce.",
            "Visa Inc. is classified as a global payments technology company.",
        ),
    ],
)
def test_passage_with_a_sector_word_is_lenient_only(ticker, head, gold, word, text, answer) -> None:
    """Catches a strict rule that accepts an industry word for the GICS label, and a lenient rule
    that ignores the same-ticker passage (kg_off arm: only the 10-K passage is cited)."""
    got = recorded(
        "operates_in_sector",
        head,
        ticker,
        (gold,),
        [("bf7488ec198a51d4", "rag", ticker, text)],
        answer,
        "kg_off",
    )
    assert word in text and word in answer
    assert flags(got) == (False, False, True, True)


@pytest.mark.parametrize("config", ARMS)
def test_hospitality_gives_the_same_flags_in_both_arms(config) -> None:
    """Catches a rule that depends on the arm: strict False and lenient True ('hospitality')
    must come out the same with the kg route on or off."""
    text = "Hilton is one of the largest hospitality companies in the world, with 7,530 properties."
    got = recorded(
        "operates_in_sector",
        "Hilton Worldwide Holdings Inc.",
        "HLT",
        ("Consumer Discretionary",),
        [("fe97b22fc5a85c9c", "rag", "HLT", text)],
        "Hilton Worldwide Holdings Inc. is in the hospitality industry [1].",
        config,
    )
    assert flags(got) == (False, False, True, True)


def test_kg_fact_with_the_gold_label_is_a_strict_hit() -> None:
    """Catches a kg citation that is not matched after the '<head> <relation> ' prefix, or whose
    '(source: reference)' tail breaks the match."""
    cites = [
        (
            "kg:c50a5df90e1a6c48",
            "kg",
            None,
            "AbbVie Inc. operates_in_sector Health Care (source: reference)",
        ),
        ("bf7488ec198a51d4", "rag", "ABBV", "AbbVie is a biopharmaceutical company."),
    ]
    got = recorded(
        "operates_in_sector",
        "AbbVie Inc.",
        "ABBV",
        (HEALTH,),
        cites,
        "AbbVie Inc. operates in the Health Care sector [1].",
    )
    assert flags(got) == (True, True, True, True)


# ---- which records answer (S1) ------------------------------------------------------------------


@pytest.mark.parametrize(
    "fact",
    [
        "Apple Inc. supplied_by Health Care",
        "Pear Inc. operates_in_sector Health Care",
        "Apple Inc. operates_in_sectors Health Care",
    ],
)
def test_kg_fact_of_another_relation_or_head_never_answers(fact) -> None:
    """Catches a kg match on the gold string alone, ignoring the fact's head or relation."""
    record = kg(fact)
    assert scoring.answering_text(SECTOR_ASK, record) is None
    assert not scoring.evidence_hit(SECTOR_ASK, [record])
    assert not scoring.answer_hit(SECTOR_ASK, "answered", "Health Care", [record])


def test_kg_gold_in_the_head_does_not_count_only_the_tail_does() -> None:
    """Catches a kg match on the whole fact text: the gold inside the head name is no answer."""
    asked = Asked("operates_in_sector", "Health Care Corp.", "HCC", (HEALTH,))
    record = kg("Health Care Corp. operates_in_sector Utilities")
    assert not scoring.evidence_hit(asked, [record])


@pytest.mark.parametrize("ticker", ["MSFT", None])
def test_sql_row_of_another_ticker_or_no_ticker_never_answers(ticker) -> None:
    """Catches a SQL match that ignores the row's ticker (ticker None included)."""
    record = sql("late_payments", ticker, "vendor_name=Acme Corp")
    assert not scoring.evidence_hit(LATE_ASK, [record])
    assert not scoring.answer_hit(LATE_ASK, "answered", "Acme Corp", [record])


def test_sql_row_of_the_right_query_and_ticker_answers() -> None:
    """Catches a rule so strict that no row answers (the positive anchor for the cases above)."""
    record = sql("late_payments", "AAPL", "vendor_name=Acme Corp")
    assert scoring.evidence_hit(LATE_ASK, [record])
    assert scoring.answer_hit(LATE_ASK, "answered", "Acme Corp", [record])


def test_sql_answers_only_for_the_queries_of_the_relation() -> None:
    """Catches a query list shared across relations: company_overview must not answer
    pays_late_to, late_payments must not answer operates_in_sector."""
    assert not scoring.evidence_hit(LATE_ASK, [sql("company_overview", "AAPL", "Acme Corp")])
    assert not scoring.evidence_hit(SECTOR_ASK, [sql("late_payments", "AAPL", HEALTH)])
    assert scoring.evidence_hit(SECTOR_ASK, [sql("company_overview", "AAPL", HEALTH)])


@pytest.mark.parametrize("relation", ["supplied_by", "pays_late_to", "shares_vendor_with"])
def test_a_passage_answers_no_relation_but_the_sector(relation) -> None:
    """Catches a passage that answers an ERP relation because its text holds the gold."""
    asked = Asked(relation, "Apple Inc.", "AAPL", ("Acme Corp",))
    assert not scoring.evidence_hit(asked, [rag("AAPL", "Acme Corp is a supplier")])


def test_a_passage_answers_the_sector_only_for_the_same_ticker() -> None:
    """Catches a passage match that ignores its ticker."""
    assert scoring.evidence_hit(SECTOR_ASK, [rag("AAPL", "a Health Care business")])
    assert not scoring.evidence_hit(SECTOR_ASK, [rag("MSFT", "a Health Care business")])
    assert not scoring.evidence_hit(SECTOR_ASK, [rag(None, "a Health Care business")])


def test_question_ticker_none_means_no_sql_or_rag_record_answers() -> None:
    """Catches 'None == None' counting a record without a ticker as the asked company's."""
    for asked, record in (
        (Asked("pays_late_to", "X", None, ("Acme",)), sql("late_payments", None, "Acme")),
        (Asked(scoring.SECTOR, "X", None, ("Acme",)), rag(None, "Acme")),
    ):
        assert not scoring.evidence_hit(asked, [record])
        assert not scoring.answer_hit(asked, "answered", "Acme", [record])
    fact = kg("X operates_in_sector Acme")
    assert scoring.evidence_hit(Asked(scoring.SECTOR, "X", None, ("Acme",)), [fact])


# ---- evidence hit (S2) --------------------------------------------------------------------------


def test_evidence_hit_ignores_case_and_needs_only_one_record() -> None:
    """Catches a case-sensitive match or one that needs every record to hold the gold."""
    records = [sql("late_payments", "AAPL", "other"), sql("late_payments", "AAPL", "ACME CORP")]
    assert scoring.evidence_hit(LATE_ASK, records)


# ---- answer hit (S3) ----------------------------------------------------------------------------


def test_gold_in_the_answer_but_not_in_a_cited_answering_record_is_no_hit() -> None:
    """Catches an answer hit that needs only the answer to state the gold (or any cited record
    to hold it): the answering cited row lacks it, a non-answering one holds it."""
    cited = [
        sql("late_payments", "AAPL", "vendor_name=Other"),
        sql("vendor_payments", "AAPL", "Acme Corp"),
    ]
    assert not scoring.answer_hit(LATE_ASK, "answered", "It pays Acme Corp.", cited)


def test_gold_in_a_cited_answering_record_but_not_in_the_answer_is_no_hit() -> None:
    """Catches an answer hit that needs only the cited record to hold the gold."""
    cited = [sql("late_payments", "AAPL", "vendor_name=Acme Corp")]
    assert not scoring.answer_hit(LATE_ASK, "answered", "No late payments were found.", cited)


def test_gold_in_an_uncited_evidence_record_is_not_an_answer_hit() -> None:
    """Catches an answer hit computed from the evidence instead of the cited records."""
    got = recorded("pays_late_to", "Apple Inc.", "AAPL", ("Acme Corp",), [], "Acme Corp")
    assert not got.answer_hit
    evidence = (sql("late_payments", "AAPL", "Acme Corp"),)
    got = harness.rescored(dataclasses.replace(got, evidence=evidence))
    assert (got.evidence_hit, got.answer_hit) == (True, False)


@pytest.mark.parametrize("outcome", ["not_found", "refused", "error"])
def test_only_an_answered_ask_can_be_an_answer_hit(outcome) -> None:
    """Catches an answer hit for an ask that did not answer, though text and gold match."""
    cited = [sql("late_payments", "AAPL", "Acme Corp")]
    assert not scoring.answer_hit(LATE_ASK, outcome, "Acme Corp", cited)
    assert not scoring.answer_hit(LATE_ASK, outcome, "Acme Corp", cited, lenient=True)


# ---- lenient flags (S4) -------------------------------------------------------------------------

RETAIL_ASK = Asked("operates_in_sector", "Shop Inc.", "SHOP", ("Consumer Discretionary",))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("a large Retailer of goods", True),
        ("sells to the preretail trade", False),
        ("seafood hotel", True),
    ],
)
def test_lenient_word_matches_at_a_word_start_ignoring_case(text, expected) -> None:
    """Catches a plain substring match ('retail' inside 'preretail') or a case-sensitive one."""
    assert scoring.evidence_hit(RETAIL_ASK, [rag("SHOP", text)], lenient=True) is expected


def test_lenient_word_in_a_word_middle_does_not_count_for_media() -> None:
    """Catches substring matching for the word 'media company' inside longer words."""
    asked = Asked("operates_in_sector", "Net Inc.", "NET", ("Communication Services",))
    assert not scoring.evidence_hit(asked, [rag("NET", "the intermedia company")], lenient=True)
    assert scoring.evidence_hit(asked, [rag("NET", "a Media Company")], lenient=True)


def test_lenient_answer_needs_the_word_in_answer_and_in_a_cited_answering_record() -> None:
    """Catches a lenient answer hit that checks the word in only one of answer, cited record, or
    that accepts a passage of another company."""
    cited = [rag("SHOP", "a retail chain")]
    assert scoring.answer_hit(RETAIL_ASK, "answered", "It is a retail chain.", cited, lenient=True)
    assert not scoring.answer_hit(RETAIL_ASK, "answered", "It is a chain.", cited, lenient=True)
    other = [rag("SHOP", "a chain")]
    assert not scoring.answer_hit(RETAIL_ASK, "answered", "It is retail.", other, lenient=True)
    foreign = [rag("OTHER", "a retail chain")]
    assert not scoring.answer_hit(RETAIL_ASK, "answered", "A retail chain.", foreign, lenient=True)


@pytest.mark.parametrize(
    ("answer", "text"),
    [
        ("Consumer Discretionary", "its sector is Consumer Discretionary"),
        ("Consumer Discretionary and retail", "retail, Consumer Discretionary"),
        ("nothing", "nothing"),
    ],
)
def test_lenient_is_never_below_strict(answer, text) -> None:
    """Catches a lenient rule that replaces the gold match instead of adding to it."""
    cited = [rag("SHOP", text)]
    strict = scoring.answer_hit(RETAIL_ASK, "answered", answer, cited)
    lenient = scoring.answer_hit(RETAIL_ASK, "answered", answer, cited, lenient=True)
    assert lenient >= strict
    strict_e = scoring.evidence_hit(RETAIL_ASK, cited)
    assert scoring.evidence_hit(RETAIL_ASK, cited, lenient=True) >= strict_e


def test_lenient_equals_strict_for_the_other_relations() -> None:
    """Catches sector words applied to a relation other than operates_in_sector."""
    asked = Asked("pays_late_to", "Apple Inc.", "AAPL", (HEALTH,))
    cited = [sql("late_payments", "AAPL", "pharmaceutical supplier")]
    assert not scoring.evidence_hit(asked, cited, lenient=True)
    assert not scoring.answer_hit(asked, "answered", "a pharmaceutical firm", cited, lenient=True)


# ---- errors (S5) and cited records --------------------------------------------------------------


def test_an_errored_ask_has_all_four_flags_false() -> None:
    """Catches rescoring that scores an errored ask from its recorded evidence and citations,
    lenient flags included (a retail passage cited, answer and gold present)."""
    cites = [("c1", "rag", "SHOP", "a retail chain, Consumer Discretionary")]
    got = recorded(
        "operates_in_sector",
        "Shop Inc.",
        "SHOP",
        ("Consumer Discretionary",),
        cites,
        "Consumer Discretionary retail",
        error="RetrievalError",
    )
    assert flags(got) == (False, False, False, False)
    ok = recorded(
        "operates_in_sector",
        "Shop Inc.",
        "SHOP",
        ("Consumer Discretionary",),
        cites,
        "Consumer Discretionary",
    )
    assert flags(ok) == (True, True, True, True)


def test_cited_records_name_a_sql_citation_by_its_query_only() -> None:
    """Catches a record name of the whole citation id for SQL, or a split id for other sources."""
    out = harness.Outcome(
        "q",
        "pays_late_to",
        "kg_on",
        "answered",
        (),
        False,
        False,
        None,
        citations=("vendor_payments:AZO:297", "kg:5e8d2b6d076c7ee1", "93a20ee27aed9cc2"),
        citation_texts=("row", "fact", "passage"),
        citation_sources=("sql", "kg", "rag"),
        citation_tickers=("AZO", None, "V"),
    )
    assert harness.cited_records(out) == [
        Record("sql", "vendor_payments", "AZO", "row"),
        Record("kg", "kg:5e8d2b6d076c7ee1", None, "fact"),
        Record("rag", "93a20ee27aed9cc2", "V", "passage"),
    ]
