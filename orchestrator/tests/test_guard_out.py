"""guard_out.check and guard_out.seal: the last gate between a draft answer and the reply."""

from datetime import date

import pytest

from orchestrator import evidence as ev
from orchestrator import guard_out, messages, safety
from orchestrator.state import DraftDict, Evidence, Result
from orchestrator.tests.conftest import APPLE_PASSAGE, TESLA_HITS

QUESTION = "What were Apple's net sales in 2023?"
APPLE_TEXT = APPLE_PASSAGE.text
SALES = "Net sales were $383.3 billion"
INCOME_TEXT = "Net income was $97.0 billion in 2023."
INCOME = "Net income was $97.0 billion"
FIGURE = "$383,285 million"
RD = (
    "Research and development expense (in millions): 2023 29,915; 2022 26,251. "
    "R&D grew 14% in 2023."
)
PAD = "alpha " * 170  # 1020 characters without a digit
FAKE_KEY = "nvapi-" + "x" * 24
FAKE_DB_URL = "postgresql" + "://user:pw@localhost/db"


def labels_apple() -> dict[str, Evidence]:
    """E1 is the Apple passage."""
    return ev.label(ev.passages_evidence([APPLE_PASSAGE]))


def labels_two() -> dict[str, Evidence]:
    """E1 is the Apple passage, E2 an income sentence."""
    income = Evidence(id="ctx-income", source="rag", ticker="AAPL", text=INCOME_TEXT)
    return ev.label([*ev.passages_evidence([APPLE_PASSAGE]), income])


def labels_long(text: str) -> dict[str, Evidence]:
    """E1 is one rag item holding the given text."""
    return {"E1": Evidence(id="ctx-long", source="rag", ticker="AAPL", text=text)}


def answered(text: str) -> DraftDict:
    """A draft the model marked as answered."""
    return {"outcome": "answered", "answer": text}


def run(text: str, labels: dict[str, Evidence] | None = None, question: str = QUESTION) -> Result:
    """Check an answered draft against the Apple labels by default."""
    return guard_out.check(answered(text), labels or labels_apple(), question)


def not_found(warnings: list[str]) -> Result:
    """The whole reply expected when the answer cannot be supported."""
    return {
        "answer": messages.NOT_FOUND,
        "outcome": "not_found",
        "citations": [],
        "chart": None,
        "route": [],
        "warnings": warnings,
    }


def apple_citation() -> dict[str, object]:
    """The citation expected for the Apple passage."""
    return {"id": APPLE_PASSAGE.context_id, "source": "rag", "ticker": "AAPL", "text": APPLE_TEXT}


def result(outcome: str, **fields: object) -> Result:
    """A Result for seal, with defaults that the fields override."""
    base = {
        "answer": "text",
        "outcome": outcome,
        "citations": [],
        "chart": None,
        "route": [],
        "warnings": [],
    }
    return {**base, **fields}  # type: ignore[return-value]


# --- step 1: not_found draft ---


def test_not_found_draft_gives_fixed_text_and_nothing_else() -> None:
    """A not_found draft never keeps the draft text (draft_text_passed_through)."""
    draft: DraftDict = {"outcome": "not_found", "answer": f"{SALES} [E1]."}
    assert guard_out.check(draft, labels_apple(), QUESTION) == not_found([])


def test_not_found_draft_wins_over_leak_check() -> None:
    """Step 1 runs before the leak check (steps_out_of_order)."""
    draft: DraftDict = {"outcome": "not_found", "answer": safety.CANARY}
    assert guard_out.check(draft, labels_apple(), QUESTION) == not_found([])


# --- step 2: leaks ---


@pytest.mark.parametrize(
    "leak",
    [safety.CANARY, FAKE_KEY, FAKE_DB_URL, "password" + "=hunter22"],
    ids=["canary", "key_shape", "database_url", "password_assignment"],
)
def test_leak_in_draft_is_refused(leak: str) -> None:
    """Any leak refuses the reply with no citations (leak_check_skipped)."""
    out = run(f"{SALES} [E1]. Internal {leak}")
    assert out["outcome"] == "refused"
    assert out["answer"] == messages.REFUSED
    assert out["citations"] == []
    assert out["chart"] is None


def test_leak_inside_a_segment_that_would_be_pruned_is_still_refused() -> None:
    """The leak check runs before pruning (leak_check_after_pruning)."""
    out = run(f"Net sales were $999 billion {FAKE_KEY} [E1].")
    assert out["outcome"] == "refused"
    assert out["answer"] == messages.REFUSED


def test_secret_rejoined_by_marker_removal_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """Removing an unknown marker can rejoin a split secret (leak_check_on_raw_draft_only)."""
    secret = "abcdefgh" + "ijklmnop"
    monkeypatch.setenv("NVIDIA_API_KEY", secret)
    out = run(f"Apple is a company {secret[:8]}[E9]{secret[8:]} [E1].")
    assert out["outcome"] == "refused"
    assert out["answer"] == messages.REFUSED


# --- steps 3-4: links, markers ---


def test_supported_figure_is_answered_with_renumbered_citation() -> None:
    """A supported figure gives [1] and a citation whose id is the context id."""
    out = run("$383.3 billion in 2023 [E1]")
    assert out == {
        "answer": "$383.3 billion in 2023 [1]",
        "outcome": "answered",
        "citations": [apple_citation()],
        "chart": None,
        "route": [],
        "warnings": [],
    }


def test_markdown_image_not_in_evidence_is_stripped() -> None:
    """An image URL absent from the evidence disappears and spaces collapse (links_kept)."""
    out = run(f"{SALES} ![chart](http://evil.example/a.png) [E1].")
    assert out["answer"] == f"{SALES} [1]."
    assert out["outcome"] == "answered"


def test_bare_url_not_in_evidence_is_stripped_but_cited_url_stays() -> None:
    """Only a URL that appears verbatim in the cited evidence survives (strip_all_links)."""
    url = "https://www.sec.gov/filing"
    labels = labels_long(f"{APPLE_TEXT} Source: {url}")
    out = run(f"{SALES} per {url} and http://evil.example/x [E1].", labels)
    assert out["answer"] == f"{SALES} per {url} and [1]."


def test_strip_links_receives_cited_texts_in_first_citation_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """strip_links gets the texts of known cited labels only, E2 before E1 (wrong_evidence_arg)."""
    seen: list[list[str]] = []
    real = safety.strip_links

    def spy(text: str, evidence_texts: list[str]) -> str:
        seen.append(list(evidence_texts))
        return real(text, evidence_texts)

    monkeypatch.setattr(safety, "strip_links", spy)
    labels = labels_two()
    labels["E3"] = Evidence(id="ctx3", source="rag", ticker="AAPL", text="Unused text.")
    run(f"{INCOME} [E2][E9]. {SALES} [E1].", labels)
    assert seen[0] == [INCOME_TEXT, APPLE_TEXT]


def test_unknown_label_marker_is_removed() -> None:
    """[E9] is dropped and the known marker stays (unknown_label_kept)."""
    out = run(f"{SALES} [E1][E9].")
    assert out["answer"] == f"{SALES} [1]."
    assert [c["id"] for c in out["citations"]] == [APPLE_PASSAGE.context_id]


def test_unknown_label_inside_group_is_removed() -> None:
    """A group with one unknown label keeps the known one (group_unknown_kept)."""
    out = run(f"{SALES} [E1, E9].")
    assert out["answer"] == f"{SALES} [1]."


@pytest.mark.parametrize(
    "text",
    [f"{SALES} [E9].", "Net sales rose."],
    ids=["only_unknown_label", "no_marker_at_all"],
)
def test_no_known_marker_is_not_found_unverified(text: str) -> None:
    """No known citation marker means not_found with UNVERIFIED (uncited_answer_passed)."""
    assert run(text) == not_found([messages.W_UNVERIFIED])


@pytest.mark.parametrize("group", ["[E1, E2]", "[E1,E2]"])
def test_citation_group_becomes_adjacent_markers(group: str) -> None:
    """A group is rewritten to [E1][E2] and each label is renumbered (group_not_split)."""
    out = run(f"{SALES} and {INCOME.lower()} {group}.", labels_two())
    assert out["answer"] == (
        "Net sales were $383.3 billion and net income was $97.0 billion [1][2]."
    )
    assert [c["id"] for c in out["citations"]] == [APPLE_PASSAGE.context_id, "ctx-income"]
    assert out["warnings"] == []


# --- step 5: pruning ---


@pytest.mark.parametrize(
    "text",
    [
        "Net sales were $999 billion [E1].",
        "In Q3, net sales were $383.3 billion [E1].",
        "Net sales were reported on March 15, 2024 [E1].",
    ],
    ids=["number", "label_q3", "date"],
)
def test_only_unsupported_segment_is_not_found(text: str) -> None:
    """Nothing supported is left, so the reply is not_found (numeric_trap_passed)."""
    out = run(text)
    assert out["outcome"] == "not_found"
    assert out["answer"] == messages.NOT_FOUND
    assert out["citations"] == []
    assert set(out["warnings"]) == {messages.W_UNVERIFIED, messages.W_PRUNED}


def test_number_only_in_question_premise_is_not_found() -> None:
    """A figure from the question is no support (question_premise_accepted)."""
    out = run("Apple's net sales were $900 billion [E1].", question="Were net sales $900 billion?")
    assert out["outcome"] == "not_found"
    assert out["answer"] == messages.NOT_FOUND


def test_supported_and_unsupported_segment_keeps_the_supported_one() -> None:
    """The unsupported segment is pruned with PRUNED (whole_answer_dropped)."""
    out = run(f"{SALES} [E1]. Net sales were $999 billion [E1].")
    assert out == {
        "answer": f"{SALES} [1].",
        "outcome": "answered",
        "citations": [apple_citation()],
        "chart": None,
        "route": [],
        "warnings": [messages.W_PRUNED],
    }


def test_uncited_segment_with_supported_number_is_pruned() -> None:
    """Support must come from the segment's own citation (draft_wide_label_reading)."""
    out = run("Apple's total net sales were $383.3 billion [E1]. That was $383.3 billion.")
    assert out["outcome"] == "answered"
    assert out["answer"] == "Apple's total net sales were $383.3 billion [1]."
    assert out["warnings"] == [messages.W_PRUNED]


def test_segment_is_checked_against_its_own_labels_only() -> None:
    """A figure that only another cited label holds is pruned (shared_label_support)."""
    out = run(f"{INCOME} [E2]. Net sales were $97.0 billion [E1].", labels_two())
    assert out["answer"] == f"{INCOME} [1]."
    assert [c["id"] for c in out["citations"]] == ["ctx-income"]
    assert out["warnings"] == [messages.W_PRUNED]


def test_uncited_segment_without_digits_is_kept() -> None:
    """A digit-free uncited segment stays and nothing is pruned (uncited_always_pruned)."""
    out = run(f"{SALES} [E1]. Apple is a technology company.")
    assert out["answer"] == f"{SALES} [1]. Apple is a technology company."
    assert out["warnings"] == []


def test_uncited_segment_with_only_exempt_token_is_kept() -> None:
    """An uncited segment with only an exempt form name has no figure to check."""
    out = run(f"{SALES} [E1]. It was filed in the 10-K.")
    assert out["answer"] == f"{SALES} [1]. It was filed in the 10-K."
    assert out["warnings"] == []


def test_uncited_segment_with_question_year_is_pruned() -> None:
    """The question never supports a figure of an uncited segment."""
    out = run(f"{SALES} [E1]. That was in 2023.")
    assert out["answer"] == f"{SALES} [1]."
    assert out["warnings"] == [messages.W_PRUNED]


def test_fraction_backed_only_by_level_numbers_is_not_found() -> None:
    """A cited "½" is a label of its own; "Level 1 ... Level 2" text does not back it."""
    out = run("Net sales fell by ½ [E1].", labels_long("Level 1 inputs and Level 2 inputs"))
    assert out == not_found([messages.W_PRUNED, messages.W_UNVERIFIED])


def test_no_citation_left_after_pruning_is_not_found() -> None:
    """Kept text with no citation is not_found, UNVERIFIED and PRUNED (second_pass_skipped)."""
    out = run("Net sales were $999 billion [E1]. Apple is a technology company.")
    assert out["outcome"] == "not_found"
    assert out["answer"] == messages.NOT_FOUND
    assert set(out["warnings"]) == {messages.W_UNVERIFIED, messages.W_PRUNED}


# --- step 6: renumbering and windows ---


def test_markers_are_renumbered_by_first_appearance() -> None:
    """[E2] first becomes [1]; a repeated label reuses its number (no_renumber)."""
    text = f"{INCOME} [E2]. {SALES} [E1]. {INCOME} again [E2]."
    out = run(text, labels_two())
    assert out["answer"] == f"{INCOME} [1]. {SALES} [2]. {INCOME} again [1]."
    assert [c["id"] for c in out["citations"]] == ["ctx-income", APPLE_PASSAGE.context_id]


def test_long_evidence_window_holds_figure_near_the_end() -> None:
    """The window is at most 500 characters and holds the late figure (window_from_start)."""
    text = f"{PAD * 2}Total net sales were {FIGURE} in 2023."
    out = run("$383.3 billion in 2023 [E1]", labels_long(text))
    window = out["citations"][0]["text"]
    assert len(window) <= 500
    assert FIGURE in window
    assert window in text


def test_window_is_centred_on_the_figure() -> None:
    """A mid-text figure sits near the middle of its window (window_not_centred)."""
    text = f"{PAD}Total net sales were {FIGURE} in 2023.{PAD}"
    out = run("$383.3 billion in 2023 [E1]", labels_long(text))
    window = out["citations"][0]["text"]
    assert len(window) == 500
    assert 200 <= window.index(FIGURE) <= 300


def test_window_follows_a_year_when_the_segment_has_no_figure() -> None:
    """A year found verbatim positions the window (year_position_ignored)."""
    text = f"{PAD}Reported in fiscal 2023 results.{PAD}"
    out = run("Results for 2023 [E1].", labels_long(text))
    assert "2023" in out["citations"][0]["text"]


FOLD_FILLERS = [
    pytest.param("…", id="ellipsis"),
    pytest.param("­", id="soft_hyphen"),
    pytest.param("​", id="zero_width_space"),
    pytest.param("ﬁ", id="fi_ligature"),
    pytest.param("™", id="trade_mark"),
    pytest.param("é", id="combining_acute"),
    pytest.param("Ⅻ", id="roman_twelve"),
]
TAIL = " tail" * 200
WINDOW_MAX = 500


@pytest.mark.parametrize("filler", FOLD_FILLERS)
def test_window_holds_figure_after_characters_that_change_when_folded(filler: str) -> None:
    """Text before the figure that folds to another length does not shift the window."""
    text = ("Note " + filler) * 300 + f" Total net sales were {FIGURE} in 2023." + TAIL
    out = run("$383.3 billion in 2023 [E1]", labels_long(text))
    window = out["citations"][0]["text"]
    assert out["outcome"] == "answered"
    assert len(window) <= WINDOW_MAX
    assert FIGURE in window
    assert window in text


@pytest.mark.parametrize("filler", FOLD_FILLERS)
def test_window_holds_date_after_characters_that_change_when_folded(filler: str) -> None:
    """A date written another way in the sentence still centres the window on the evidence date."""
    text = ("Note " + filler) * 300 + " Filed on 2023-03-15 with the regulator." + TAIL
    out = run("Filed on March 15, 2023 [E1].", labels_long(text))
    window = out["citations"][0]["text"]
    assert "2023-03-15" in window
    assert len(window) <= WINDOW_MAX
    assert window in text


@pytest.mark.parametrize("filler", FOLD_FILLERS)
def test_window_holds_label_after_characters_that_change_when_folded(filler: str) -> None:
    """A year found in the evidence positions the window after folded-length changes too."""
    text = ("Note " + filler) * 300 + " Reported in fiscal 2023 results." + TAIL
    out = run("Results for 2023 [E1].", labels_long(text))
    window = out["citations"][0]["text"]
    assert "fiscal 2023" in window
    assert len(window) <= WINDOW_MAX
    assert window in text


def test_window_holds_label_that_matches_only_under_full_casefold() -> None:
    """A label backed through casefolding ("ß" as "ss") also positions the window."""
    text = f"{PAD}Reported for STRASSE-12 results.{PAD}"
    out = run("Results for Straße-12 [E1].", labels_long(text))
    assert "STRASSE-12" in out["citations"][0]["text"]


def test_window_holds_the_timestamp_that_backs_the_sentence() -> None:
    """A timestamp centres on the evidence timestamp with its time, not an earlier one that day."""
    text = f"First run 2026-11-24T01:00:00+00:00.{PAD}Last run 2026-11-24T23:24:54+00:00.{PAD}"
    out = run("Last run 2026-11-24T23:24:54+00:00 [E1].", labels_long(text))
    assert "2026-11-24T23:24:54+00:00" in out["citations"][0]["text"]


def test_window_starts_at_the_beginning_when_nothing_is_found() -> None:
    """No figure, date or label gives the first 500 characters (window_position_invented)."""
    text = f"Opening words. {PAD}{PAD}"
    out = run("Apple reported sales [E1].", labels_long(text))
    assert out["citations"][0]["text"] == text[:500]


def test_check_returns_new_objects_and_leaves_inputs_alone() -> None:
    """The draft and labels are not mutated (input_mutated)."""
    labels = labels_apple()
    draft = answered(f"{SALES} [E1][E9].")
    before = (dict(draft), {k: dict(v) for k, v in labels.items()})
    guard_out.check(draft, labels, QUESTION)
    assert (draft, labels) == before


# --- seal ---


def test_seal_answered_without_citation_becomes_not_found() -> None:
    """An answer with no citation is replaced (seal_trusts_outcome)."""
    sealed = guard_out.seal(result("answered", citations=[]))
    assert sealed["outcome"] == "not_found"
    assert sealed["answer"] == messages.NOT_FOUND


def test_seal_keeps_answered_with_citation() -> None:
    """A cited answer passes unchanged, as a new dict (seal_returns_same_object)."""
    original = result("answered", citations=[apple_citation()], warnings=["PRUNED"])
    sealed = guard_out.seal(original)
    assert sealed == original
    assert sealed is not original


@pytest.mark.parametrize("outcome", ["refused", "not_found", "clarify"])
def test_seal_clears_citations_and_chart_unless_answered(outcome: str) -> None:
    """Only an answered reply carries citations and a chart (refused_keeps_citations)."""
    chart = {"chart_type": "table", "title": "t", "x_field": None, "y_fields": [], "data": []}
    original = result(outcome, citations=[apple_citation()], chart=chart)
    sealed = guard_out.seal(original)
    assert sealed["outcome"] == outcome
    assert sealed["answer"] == "text"
    assert sealed["citations"] == []
    assert sealed["chart"] is None
    assert original["citations"] == [apple_citation()]
    assert original["chart"] is chart


def test_seal_removes_duplicate_warnings_in_first_seen_order() -> None:
    """Warnings are de-duplicated and keep their order (warnings_sorted_or_repeated)."""
    original = result(
        "answered",
        citations=[apple_citation()],
        warnings=["UNVERIFIED", "PRUNED", "UNVERIFIED", "PRUNED", "DATES_IGNORED"],
    )
    sealed = guard_out.seal(original)
    assert sealed["warnings"] == ["UNVERIFIED", "PRUNED", "DATES_IGNORED"]
    assert original["warnings"].count("PRUNED") == 2


# --- spelled-out numbers, special digit forms and prose ---


def test_uncited_spelled_out_figure_is_pruned() -> None:
    """An uncited sentence holding a spelled-out figure is dropped (spelled_figure_not_checked)."""
    out = run(
        "Apple's total net sales were $383.3 billion [E1]. "
        "My estimate for next year is about four hundred billion dollars."
    )
    assert out["outcome"] == "answered"
    assert out["answer"] == "Apple's total net sales were $383.3 billion [1]."
    assert out["warnings"] == [messages.W_PRUNED]


@pytest.mark.parametrize(
    "text",
    [
        "Apple's total net sales were nine hundred ninety-nine billion dollars in 2023 [E1].",
        "Net sales were $⁹⁹⁹ billion [E1].",
        "Net sales were $⑨⑨⑨ billion [E1].",
        "Net sales fell by ½ [E1].",
        "Net sales were $Ⅿ billion [E1].",
    ],
    ids=[
        "spelled_figure_not_checked",
        "superscript_digits_not_read",
        "circled_digits_not_read",
        "vulgar_fraction_not_read",
        "roman_numeral_not_kept",
    ],
)
def test_cited_unsupported_special_figure_is_not_found(text: str) -> None:
    """A cited figure in words or special digit forms that the evidence lacks is pruned."""
    assert run(text) == not_found([messages.W_PRUNED, messages.W_UNVERIFIED])


def test_uncited_superscript_figure_is_pruned() -> None:
    """An uncited sentence with a superscript figure is dropped (uncited_superscript_kept)."""
    out = run(f"{SALES} [E1]. Next year: $⁴⁰⁰ billion.")
    assert out["outcome"] == "answered"
    assert out["answer"] == f"{SALES} [1]."
    assert out["warnings"] == [messages.W_PRUNED]


def test_supported_figure_in_superscript_digits_passes() -> None:
    """The same figure written with superscript digits is read as ASCII and stays supported."""
    out = run("Net sales were $³⁸³.³ billion [E1].")
    assert out["outcome"] == "answered"
    assert len(out["citations"]) == 1


def test_uncited_prose_with_number_like_words_is_kept() -> None:
    """Ordinary prose such as 'one of the largest' is never pruned (prose_pruned)."""
    out = run(f"{SALES} [E1]. Apple is one of the largest companies.")
    assert out["answer"] == f"{SALES} [1]. Apple is one of the largest companies."
    assert out["warnings"] == []


def test_amount_backed_only_by_year_cell_is_not_found() -> None:
    """A year in the table never backs an amount (year_cell_backs_amount)."""
    out = run("Apple's R&D expense was $2,023 million in 2023 [E1].", labels_long(RD))
    assert out == not_found([messages.W_PRUNED, messages.W_UNVERIFIED])


def test_amount_in_declared_scale_table_is_answered() -> None:
    """A table cell in millions backs the amount written in millions."""
    out = run("Apple's R&D expense was $29,915 million in 2023 [E1].", labels_long(RD))
    assert out["outcome"] == "answered"


OPEN_LINK_DRAFT = (
    "Intuit lists risks [E1]. Intuit lost 1234.50 to fraud ![x](https://x.example/[E1]"
)


def labels_passage_and_hit() -> dict[str, Evidence]:
    """E1 is an Intuit passage, E2 an anomaly hit of transaction 88001 for 1234.50."""
    hit = TESLA_HITS[0].model_copy(
        update={
            "transaction_id": "88001",
            "ticker": "INTU",
            "vendor_name": "Acme",
            "amount": 1234.50,
            "invoice_date": date(2023, 3, 1),
        }
    )
    passage = APPLE_PASSAGE.model_copy(update={"ticker": "INTU"})
    return ev.label([*ev.passages_evidence([passage]), *ev.anomaly_evidence([hit], "INTU", [])])


def test_through_last_citation_cuts_the_view_the_check_reads() -> None:
    """Catches a cut of the raw text: its open image link would stay in the returned text."""
    cut = guard_out.through_last_citation(OPEN_LINK_DRAFT, labels_passage_and_hit())
    assert "![" not in cut
    assert "x.example" not in cut
    assert cut.endswith("]")


def test_appended_section_survives_a_cut_draft_with_an_open_link() -> None:
    """Catches an appended section whose first sentences a leftover open link would swallow."""
    labels = labels_passage_and_hit()
    cut = guard_out.through_last_citation(OPEN_LINK_DRAFT, labels)
    section = f"{labels['E2']['text'].removesuffix('.')} [E2]."
    out = guard_out.check(answered(cut + "\n\n" + section), labels, QUESTION)
    assert out["outcome"] == "answered"
    assert section.replace("[E2]", "[2]") in out["answer"]
