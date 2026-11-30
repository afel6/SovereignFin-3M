"""Anomaly questions on routes with filing passages: stored anomaly hits reach the answer."""

import time
from datetime import date

import pytest

from orchestrator import answer, entities, graph, messages, routing
from orchestrator.api_contract import AskRequest
from orchestrator.evidence import anomaly_text
from orchestrator.tests.conftest import (
    APPLE_PASSAGE,
    TESLA_HITS,
    draft_json,
    plan_json,
)

HANG_GUARD_S = 60
HIT_COUNT = 7
PLAN_LIMIT = 5
FIRST_TRANSACTION = 88001
LLM_CALLS = 2
PASSAGE_ID = "1a2b3c4d5e6f7a8b"
INTUIT_PASSAGE = APPLE_PASSAGE.model_copy(update={"context_id": PASSAGE_ID, "ticker": "INTU"})
INTUIT_HITS = [
    TESLA_HITS[0].model_copy(
        update={
            "transaction_id": str(FIRST_TRANSACTION + n),
            "ticker": "INTU",
            "score": 0.98 - n / 100,
        }
    )
    for n in range(HIT_COUNT)
]
SHOWN_IDS = [hit.transaction_id for hit in INTUIT_HITS[:PLAN_LIMIT]]
RED_FLAGS = "What are the top 5 red flags for Intuit Inc.?"
TEN_K_FLAGS = "What are the red flags in Intuit's 10-K?"
RISK_FACTORS = "What risk factors does Intuit list in its 10-K?"
RAG_ANOMALY_KG = plan_json(routes=["rag", "anomaly", "kg"], companies=["Intuit"], limit=PLAN_LIMIT)
RAG_ANOMALY = plan_json(routes=["rag", "anomaly"], companies=["Intuit"], limit=PLAN_LIMIT)
PASSAGE_ONLY = draft_json("Intuit describes its risks [E1].")


def ask(graphs, question):
    """Answer one question with a hang-guard deadline."""
    request = AskRequest(question=question, thread_id=None, mode="cloud")
    return graph.answer(graphs, request, time.monotonic() + HANG_GUARD_S)


def run(memory_graphs, stub_llm, fake_engines, question, plan, draft, hits=INTUIT_HITS):
    """Run one question with the passage, the hits and the scripted plan and draft."""
    fake_engines.returns.update(
        {"search": [INTUIT_PASSAGE], "top_anomalies": list(hits), "lookup": []}
    )
    stub = stub_llm([plan, draft])
    response = ask(memory_graphs, question)
    assert len(stub.calls) == LLM_CALLS
    return response


def ids(response):
    return [citation.id for citation in response.citations]


def test_not_found_draft_still_quotes_the_hits(memory_graphs, stub_llm, fake_engines):
    """Catches a not_found reply although hits exist and the model found nothing."""
    response = run(
        memory_graphs,
        stub_llm,
        fake_engines,
        RED_FLAGS,
        RAG_ANOMALY_KG,
        draft_json("", "not_found"),
    )
    assert response.outcome == "answered"
    assert ids(response) == SHOWN_IDS
    assert response.answer.startswith(answer.ANOMALY_LEAD)


def test_rejected_draft_quotes_the_hits_and_keeps_its_warnings(
    memory_graphs, stub_llm, fake_engines
):
    """Catches a rejected draft that stays not_found, or one whose warnings are dropped."""
    response = run(
        memory_graphs,
        stub_llm,
        fake_engines,
        RED_FLAGS,
        RAG_ANOMALY_KG,
        draft_json("Intuit reported 99 red flags [E1]."),
    )
    assert response.outcome == "answered"
    assert ids(response) == SHOWN_IDS
    assert set(response.warnings) == {messages.W_PRUNED, messages.W_UNVERIFIED}


def test_passage_only_draft_gets_the_anomaly_section_appended(
    memory_graphs, stub_llm, fake_engines
):
    """Catches an answer that keeps only the passage sentence and omits the hits."""
    response = run(memory_graphs, stub_llm, fake_engines, RED_FLAGS, RAG_ANOMALY_KG, PASSAGE_ONLY)
    assert response.outcome == "answered"
    assert ids(response) == [PASSAGE_ID, *SHOWN_IDS]
    sentences = [
        f"{anomaly_text(hit).removesuffix('.')} [{n}]."
        for n, hit in enumerate(INTUIT_HITS[:PLAN_LIMIT], start=2)
    ]
    expected = (
        "Intuit describes its risks [1].\n\n" + answer.ANOMALY_LEAD + "\n" + " ".join(sentences)
    )
    assert response.answer == expected
    assert answer.REST_IN_CHART not in response.answer


def test_draft_citing_a_hit_is_left_as_it_is(memory_graphs, stub_llm, fake_engines):
    """Catches an append or rewrite of an answer that already cites an anomaly hit."""
    first_hit = INTUIT_HITS[0].transaction_id
    response = run(
        memory_graphs,
        stub_llm,
        fake_engines,
        RED_FLAGS,
        RAG_ANOMALY_KG,
        draft_json(f"Transaction {first_hit} was flagged [E2]."),
    )
    assert response.outcome == "answered"
    assert ids(response) == [first_hit]
    assert answer.ANOMALY_LEAD not in response.answer


def test_ten_k_red_flags_question_gets_the_anomaly_section(memory_graphs, stub_llm, fake_engines):
    """Catches an append that requires a question without a filing mention."""
    response = run(memory_graphs, stub_llm, fake_engines, TEN_K_FLAGS, RAG_ANOMALY, PASSAGE_ONLY)
    assert response.outcome == "answered"
    assert ids(response) == [PASSAGE_ID, *SHOWN_IDS]


def test_question_without_an_anomaly_word_keeps_its_draft(memory_graphs, stub_llm, fake_engines):
    """Catches an append triggered by the plan's anomaly route instead of the question words."""
    response = run(memory_graphs, stub_llm, fake_engines, RISK_FACTORS, RAG_ANOMALY, PASSAGE_ONLY)
    assert response.outcome == "answered"
    assert ids(response) == [PASSAGE_ID]
    assert answer.ANOMALY_LEAD not in response.answer


def test_question_without_an_anomaly_word_keeps_not_found(memory_graphs, stub_llm, fake_engines):
    """Catches a hit-only answer given to a question that does not ask for anomalies."""
    response = run(
        memory_graphs,
        stub_llm,
        fake_engines,
        RISK_FACTORS,
        RAG_ANOMALY,
        draft_json("", "not_found"),
    )
    assert response.outcome == "not_found"
    assert response.answer == messages.NOT_FOUND


def test_only_the_empty_anomaly_item_keeps_not_found(memory_graphs, stub_llm, fake_engines):
    """Catches an answer built from the 'no stored anomaly scores' item."""
    response = run(
        memory_graphs,
        stub_llm,
        fake_engines,
        RED_FLAGS,
        RAG_ANOMALY_KG,
        draft_json("", "not_found"),
        hits=[],
    )
    assert response.outcome == "not_found"
    assert response.answer == messages.NOT_FOUND


@pytest.mark.parametrize("question", [RED_FLAGS, TEN_K_FLAGS])
def test_anomaly_question_fixtures_name_the_company(question):
    """Catches a fixture question that the anomaly rule or company linking would not read."""
    assert routing.ANOMALY_RULE.search(question.casefold())
    assert entities.link(question).tickers == ("INTU",)


def _hit_section() -> str:
    """The heading line and the hit sentences numbered after the one passage citation."""
    sentences = [
        f"{anomaly_text(hit).removesuffix('.')} [{n}]."
        for n, hit in enumerate(INTUIT_HITS[:PLAN_LIMIT], start=2)
    ]
    return answer.SECTION_BREAK + answer.ANOMALY_LEAD + answer.HEADING_BREAK + " ".join(sentences)


@pytest.mark.parametrize(
    "trailing",
    ["These are the top 5 red flags.", "In 2023, Intuit grew its revenue."],
)
def test_uncited_draft_ending_never_joins_the_hit_section(
    memory_graphs, stub_llm, fake_engines, trailing
):
    """Catches uncited draft text checked against the first hit: it drops the heading and the
    first hit, or lets a year the hit's invoice date matches back an uncited sentence."""
    draft = draft_json(f"Intuit describes its risks [E1]. {trailing}")
    response = run(memory_graphs, stub_llm, fake_engines, RED_FLAGS, RAG_ANOMALY_KG, draft)
    assert response.outcome == "answered"
    assert ids(response) == [PASSAGE_ID, *SHOWN_IDS]
    assert response.answer == "Intuit describes its risks [1]." + _hit_section()
    assert messages.W_PRUNED in response.warnings


def test_open_image_link_in_the_draft_never_reaches_the_hit_section(
    memory_graphs, stub_llm, fake_engines
):
    """Catches a cut of the raw draft: its open image link swallows the start of the hit section
    and the pruned claim comes back under the hit's citation."""
    draft = draft_json(
        "Intuit lists risks [E1]. Intuit lost 1234.50 to fraud ![x](https://x.example/[E1]"
    )
    response = run(memory_graphs, stub_llm, fake_engines, RED_FLAGS, RAG_ANOMALY_KG, draft)
    first = f"{anomaly_text(INTUIT_HITS[0]).removesuffix('.')} [2]."
    assert response.outcome == "answered"
    assert response.answer.startswith("Intuit lists risks [1].")
    assert answer.ANOMALY_LEAD in response.answer
    assert first in response.answer
    assert "lost" not in response.answer
    assert "fraud" not in response.answer
    assert ids(response) == [PASSAGE_ID, *SHOWN_IDS]


TOP_SCORE = 0.99975413
LOWER_SCORE = 0.9
MSFT_PLAN = plan_json(routes=["anomaly"], companies=["Microsoft"], limit=PLAN_LIMIT)
MSFT_Q = "Which Microsoft transactions look the most suspicious?"
MSFT_Q_2023 = "Which Microsoft transactions look the most suspicious in 2023?"
WEEKEND_PAID_ON = date(2022, 3, 20)
TIE_LINE = (
    "15 transactions of MSFT share the top anomaly score 0.99975413; showing 5 by transaction id"
)


def scored(specs, ticker="MSFT"):
    """Hits in the given order from (score, invoice year) pairs, with unique ids."""
    return [
        TESLA_HITS[1].model_copy(
            update={
                "transaction_id": f"{ticker}-{n}",
                "ticker": ticker,
                "score": score,
                "invoice_date": date(year, 6, 1),
                "paid_on": WEEKEND_PAID_ON,
            }
        )
        for n, (score, year) in enumerate(specs)
    ]


def msft_hits():
    """Ten tied 2022 hits, five tied 2023 hits at the same top score, then lower ones."""
    lower = [(LOWER_SCORE - n / 100, 2022 + n % 2) for n in range(20)]
    return scored([(TOP_SCORE, 2022)] * 10 + [(TOP_SCORE, 2023)] * 5 + lower)


def serve(fake_engines, stored):
    """Serve the first k stored hits of every top_anomalies call; calls record each k."""
    fake_engines.returns["top_anomalies"] = lambda ticker, k: stored[:k]


def anomaly_ks(fake_engines):
    return [args[1] for name, args, _ in fake_engines.calls if name == "top_anomalies"]


def ask_msft(memory_graphs, stub_llm, question=MSFT_Q):
    stub_llm([MSFT_PLAN])
    return ask(memory_graphs, question)


def test_tie_line_states_the_whole_top_score_group(memory_graphs, stub_llm, fake_engines):
    """Fails if a no-period read stops at k rows, so 15 tied hits show no tie line."""
    stored = msft_hits()
    serve(fake_engines, stored)
    response = ask_msft(memory_graphs, stub_llm)
    assert anomaly_ks(fake_engines) == [100]
    assert ids(response) == ["anomaly:MSFT:header", *[h.transaction_id for h in stored[:5]]]
    assert TIE_LINE in response.answer
    assert "(paid on 2022-03-20)" in response.answer


def test_period_question_cites_only_hits_of_that_period(memory_graphs, stub_llm, fake_engines):
    """Fails if the 2022 hits tied above the 2023 ones are cited for a 2023 question."""
    stored = msft_hits()
    serve(fake_engines, stored)
    response = ask_msft(memory_graphs, stub_llm, MSFT_Q_2023)
    assert anomaly_ks(fake_engines) == [routing.YEAR_FILTER_FETCH]
    assert ids(response)[0] == "anomaly:MSFT:header"
    assert ids(response)[1:] == [h.transaction_id for h in stored[10:15]]
    assert (
        "5 transactions of MSFT with invoices 2023-01-01 to 2023-12-31 share the top anomaly score"
        in response.answer
    )
    assert "showing" not in response.answer


def test_hits_past_the_first_read_are_read_with_a_larger_fetch(
    memory_graphs, stub_llm, fake_engines
):
    """Fails if a period with its hits beyond row 2000 is answered from the first read only."""
    stored = scored([(0.9 - n / 100000, 2022) for n in range(2000)])
    late_hits = scored([(0.5 - n / 100, 2023) for n in range(3)], ticker="MSFT")
    late_hits = [
        h.model_copy(update={"transaction_id": f"late-{n}"}) for n, h in enumerate(late_hits)
    ]
    serve(fake_engines, [*stored, *late_hits])
    response = ask_msft(memory_graphs, stub_llm, MSFT_Q_2023)
    assert anomaly_ks(fake_engines) == [routing.YEAR_FILTER_FETCH, routing.MAX_ANOMALY_FETCH]
    assert ids(response) == [h.transaction_id for h in late_hits]


def test_tie_count_is_a_lower_bound_when_every_row_read_is_tied(
    memory_graphs, stub_llm, fake_engines
):
    """Fails if a read cut at the maximum fetch states an exact tie count."""
    serve(fake_engines, scored([(TOP_SCORE, 2022)] * routing.MAX_ANOMALY_FETCH))
    response = ask_msft(memory_graphs, stub_llm)
    assert anomaly_ks(fake_engines) == [100, 400, 1600, 6400, routing.MAX_ANOMALY_FETCH]
    assert (
        f"At least {routing.MAX_ANOMALY_FETCH} transactions of MSFT share the top anomaly score "
        f"0.99975413; showing 5 by transaction id" in response.answer
    )


def test_nan_top_scores_end_the_read(memory_graphs, stub_llm, fake_engines):
    """Fails if NaN scores count as different from each other, which stops the read at once,
    or as never different, which grows it until the cap."""
    serve(fake_engines, scored([(float("nan"), 2022)] * 300))
    response = ask_msft(memory_graphs, stub_llm)
    assert anomaly_ks(fake_engines) == [100, 400]
    assert "300 transactions of MSFT share the top anomaly score nan; showing 5" in response.answer


def test_full_cap_read_without_period_hit_warns_truncated(memory_graphs, stub_llm, fake_engines):
    """Fails if a read that hit the maximum with no hit in the period gives an empty answer."""
    serve(fake_engines, scored([(0.9, 2022)] * routing.MAX_ANOMALY_FETCH))
    response = ask_msft(memory_graphs, stub_llm, MSFT_Q_2023)
    assert anomaly_ks(fake_engines) == [routing.YEAR_FILTER_FETCH, routing.MAX_ANOMALY_FETCH]
    assert response.outcome == "not_found"
    assert messages.W_ANOMALY_TRUNCATED in response.warnings


def test_tie_line_and_payment_date_reach_the_appended_section(
    memory_graphs, stub_llm, fake_engines
):
    """Fails if the section appended after a draft that cites no hit drops the tie line or
    the payment date of a weekend payment."""
    tied = scored([(0.981, 2022)] * HIT_COUNT, ticker="INTU")
    response = run(
        memory_graphs, stub_llm, fake_engines, RED_FLAGS, RAG_ANOMALY, PASSAGE_ONLY, hits=tied
    )
    assert ids(response)[0] == PASSAGE_ID
    assert ids(response)[1] == "anomaly:INTU:header"
    assert "7 transactions of INTU share the top anomaly score 0.981; showing 5" in response.answer
    assert "(paid on 2022-03-20)" in response.answer
