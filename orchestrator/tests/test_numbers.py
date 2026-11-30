"""Behaviour of number, date and label extraction and of grounding a sentence in evidence."""

import datetime
from decimal import Decimal
from pathlib import Path

import pytest

from orchestrator import numbers

D = Decimal
MILLION = D(10) ** 6
RD = (
    "Research and development expense (in millions): 2023 29,915; 2022 26,251. "
    "R&D grew 14% in 2023."
)


def _one(text: str) -> numbers.Number:
    found = numbers.extract(text).numbers
    assert len(found) == 1, found
    return found[0]


# --- extract: fields of a Number -------------------------------------------------

FIELD_CASES = [
    ("$383.3 billion", "$383.3 billion", D("383.3"), D(10) ** 9, True, 1, 4, ""),
    ("15,068", "15,068", D(15068), D(1), False, 0, 5, ""),
    ("36%", "36%", D(36), D(1), False, 0, 2, "%"),
    ("3M", "3M", D(3), MILLION, True, 0, 1, ""),
    ("20x", "20x", D(20), D(1), False, 0, 1, "x"),
    ("(5)", "(5)", D(5), D(1), False, 0, 1, ""),
    ("-7", "7", D(7), D(1), False, 0, 1, ""),
    (".5", ".5", D("0.5"), D(1), False, 1, 1, ""),
    ("$ 12", "$ 12", D(12), D(1), False, 0, 2, ""),
]


@pytest.mark.parametrize(
    "text,raw,value,scale,explicit,decimals,sig,unit",
    FIELD_CASES,
    ids=[
        "currency_word_scale",
        "thousands_commas_dropped",
        "percent_unit",
        "glued_M_suffix",
        "x_unit_not_scale",
        "parentheses_in_raw",
        "sign_ignored",
        "leading_dot_decimal",
        "currency_with_space",
    ],
)
def test_number_fields(text, raw, value, scale, explicit, decimals, sig, unit):
    """A single number carries the raw text, absolute value, scale, precision and unit."""
    n = _one(text)
    assert (n.raw, n.value, n.scale, n.explicit_scale) == (raw, value, scale, explicit)
    assert (n.decimals, n.sig_digits, n.unit) == (decimals, sig, unit)


@pytest.mark.parametrize(
    "text,sig",
    [
        ("20", 1),
        ("100", 1),
        ("0.4", 1),
        ("0.97", 2),
        ("1.0", 2),
        ("15,068", 5),
    ],
    ids=[
        "trailing_zero_kept",
        "trailing_zeros_kept",
        "leading_zero_counted",
        "leading_zero_dropped",
        "trailing_zero_after_dot_dropped",
        "commas_counted",
    ],
)
def test_sig_digits(text, sig):
    """Significant digits drop leading zeros, and trailing zeros only without a decimal point."""
    assert _one(text).sig_digits == sig


@pytest.mark.parametrize(
    "text,scale,unit",
    [
        ("5 thousand", D(10) ** 3, ""),
        ("5 thousands", D(10) ** 3, ""),
        ("5 million", MILLION, ""),
        ("5 billion", D(10) ** 9, ""),
        ("5 trillion", D(10) ** 12, ""),
        ("5bn", D(10) ** 9, ""),
        ("5 bn", D(10) ** 9, ""),
        ("5mm", MILLION, ""),
        ("5K", D(10) ** 3, ""),
        ("5k", D(10) ** 3, ""),
        ("5M", MILLION, ""),
        ("5B", D(10) ** 9, ""),
        ("5 percent", D(1), "%"),
        ("5 per cent", D(1), "%"),
    ],
)
def test_scale_words_and_suffixes(text, scale, unit):
    """Scale words and suffixes set the multiplier or the unit of the number."""
    n = _one(text)
    assert (n.value, n.scale, n.unit) == (D(5), scale, unit)


def test_single_letter_suffix_glued_to_ampersand_word_is_not_a_scale():
    """The M of "M&A" is no scale suffix: 2019 stays a year and M&A is a word."""
    n = _one("Apple's 2019 M&A deals")
    assert (n.is_year, n.value) == (True, D(2019))


def test_spaced_single_letter_is_a_scale():
    """A single-letter scale suffix may follow one space."""
    n = _one("383 B")
    assert (n.value, n.scale, n.explicit_scale) == (D(383), D(10) ** 9, True)
    assert _one("20 x").unit == "x"


@pytest.mark.parametrize("text", ["2023a", "3D", "1990s", "10b5"])
def test_number_followed_by_word_char_is_not_a_number(text):
    """A digit run glued to letters is not a number."""
    assert numbers.extract(text).numbers == ()


@pytest.mark.parametrize(
    "text,expected",
    [
        ("1899", False),
        ("1900", True),
        ("2099", True),
        ("2100", False),
        ("2,023", False),
        ("2023.0", False),
        ("$2023", False),
        ("2023%", False),
        ("2023 million", False),
    ],
)
def test_is_year_bounds(text, expected):
    """Only a bare four-digit number from 1900 to 2099 is a year."""
    assert _one(text).is_year is expected


def test_labels_are_not_numbers():
    """Quarter, fiscal-year and hyphenated tokens are labels."""
    toks = numbers.extract("Q3 FY2023 COVID-19")
    assert toks.numbers == ()
    assert toks.labels == ("Q3", "FY2023", "COVID-19")


def test_labels_strip_punctuation():
    """Surrounding punctuation is stripped from a label."""
    assert numbers.extract('("Q3,") ').labels == ("Q3",)


def test_exempt_tokens_produce_nothing():
    """Form names, item, note and rule references yield no numbers, dates or labels."""
    toks = numbers.extract("See 10-k, 10-Q, 8-K, item 7A, Item 1A, Note 12 and Rule 10b5-1.")
    assert (toks.numbers, toks.dates, toks.labels) == ((), (), ())


def test_citation_markers_produce_nothing_and_keep_positions():
    """A citation marker is ignored and later positions stay those of the input."""
    text = "[E1] sold 5"
    toks = numbers.extract(text)
    assert (toks.labels, len(toks.numbers)) == ((), 1)
    assert toks.numbers[0].start == text.index("5")


def test_start_points_at_token_in_input():
    """Each number starts where its raw text sits in the input."""
    text = "[E2] Sales rose to $1,200 from 3M and (5) or 36%."
    found = numbers.extract(text).numbers
    assert [n.raw for n in found] == ["$1,200", "3M", "(5)", "36%"]
    for n in found:
        assert text[n.start : n.start + len(n.raw)] == n.raw


# --- extract: dates ---------------------------------------------------------------


@pytest.mark.parametrize(
    "text,raw,day",
    [
        ("on 2023-03-15 it", "2023-03-15", datetime.date(2023, 3, 15)),
        ("on March 15, 2023 it", "March 15, 2023", datetime.date(2023, 3, 15)),
        ("on Mar 15 2023 it", "Mar 15 2023", datetime.date(2023, 3, 15)),
        ("on Mar. 15, 2023 it", "Mar. 15, 2023", datetime.date(2023, 3, 15)),
        ("on 15 March 2023 it", "15 March 2023", datetime.date(2023, 3, 15)),
        ("on Sept 5 2023 it", "Sept 5 2023", datetime.date(2023, 9, 5)),
        ("on MARCH 15, 2023 it", "MARCH 15, 2023", datetime.date(2023, 3, 15)),
    ],
    ids=["iso", "long_month", "abbrev_no_comma", "abbrev_dot", "day_first", "sept", "uppercase"],
)
def test_date_forms(text, raw, day):
    """Each supported date form becomes one DateToken and leaves no numbers behind."""
    toks = numbers.extract(text)
    assert [(d.raw, d.value, d.start) for d in toks.dates] == [(raw, day, text.index(raw))]
    assert toks.numbers == ()


@pytest.mark.parametrize("text", ["2023-13-45", "February 30, 2023"])
def test_invalid_date_is_not_a_date_token(text):
    """A string that is not a real calendar date gives no DateToken."""
    assert numbers.extract(text).dates == ()


# --- extract: timestamps ----------------------------------------------------------

TIMESTAMPS = [
    "2026-11-24T23:24:54.945593+00:00",
    "2026-11-24T23:24:54+00:00",
    "2026-11-24T23:24:54-08:00",
    "2026-11-24T23:24:54+05:53:28",
    "2026-11-24T23:24:54",
    "2026-11-24T23:24:54Z",
    "2026-11-24T23:24",
]
STAMP = "2026-11-24T23:24:54+00:00"
STAMP_EVIDENCE = [f"last_scored_at={STAMP}"]


@pytest.mark.parametrize("ts", TIMESTAMPS)
def test_timestamp_is_one_date_token(ts):
    """A date followed by a time is a single date token with no numbers or labels left over."""
    text = f"scored at {ts} ok"
    toks = numbers.extract(text)
    assert [(d.raw, d.value, d.start) for d in toks.dates] == [
        (ts, datetime.date(2026, 11, 24), text.index(ts))
    ]
    assert toks.numbers == ()
    assert toks.labels == ()


@pytest.mark.parametrize("ts", TIMESTAMPS)
def test_timestamp_in_row_text_backs_itself(ts):
    """A timestamp copied from the evidence row is supported."""
    assert numbers.unsupported(f"last_scored_at={ts} [E1].", [f"last_scored_at={ts}"], "") == []


@pytest.mark.parametrize("figure", ["24", "54"])
def test_time_parts_of_a_timestamp_back_no_figure(figure):
    """The hour, minute or second inside an evidence timestamp never supports a number."""
    sentence = f"{figure} invoices were flagged [E1]."
    assert numbers.unsupported(sentence, STAMP_EVIDENCE, "") == [figure]


def test_day_written_verbatim_in_an_evidence_date_backs_the_number():
    """A day that stands verbatim in an evidence date still supports the same number."""
    sentence = "The fiscal year ended September 30 [E1]."
    assert numbers.unsupported(sentence, ["The fiscal year ended September 30, 2023."], "") == []


def test_timestamp_with_other_time_on_same_day_is_unsupported():
    """The same day with a different time is not backed by the evidence timestamp."""
    other = "2026-11-24T10:00:00+00:00"
    assert numbers.unsupported(f"Scored at {other} [E1].", STAMP_EVIDENCE, "") == [other]


def test_timestamp_is_not_backed_by_date_only_evidence():
    """A sentence naming a time needs evidence that names the same time."""
    assert numbers.unsupported(f"Scored at {STAMP} [E1].", ["Scored on 2026-11-24."], "") == [STAMP]


@pytest.mark.parametrize(
    "sentence", ["Scored on 2026-11-24 [E1].", "Scored on November 24, 2026 [E1]."]
)
def test_date_only_sentence_is_backed_by_evidence_timestamp_of_that_day(sentence):
    """A date without a time is supported by an evidence timestamp of the same day."""
    evidence = ["last_scored_at=2026-11-24T23:24:54.945593+00:00"]
    assert numbers.unsupported(sentence, evidence, "") == []


def test_year_is_backed_by_year_inside_evidence_timestamp():
    """The year of an evidence timestamp supports the same year in a sentence."""
    assert numbers.unsupported("In 2026 [E1].", STAMP_EVIDENCE, "") == []


# --- declared_scale ---------------------------------------------------------------


@pytest.mark.parametrize(
    "text,expected",
    [
        ("($ in millions)", MILLION),
        ("(in millions, except per share data)", MILLION),
        ("dollars in thousands", D(10) ** 3),
        ("Amounts IN BILLIONS", D(10) ** 9),
        ("Revenue 15,068", None),
        ("born in millionaire row", None),
    ],
)
def test_declared_scale(text, expected):
    """A table caption sets the declared scale; without one it is None."""
    assert numbers.declared_scale(text) == expected


# --- matches ----------------------------------------------------------------------


def test_matches_declared_scale_applies_to_unscaled_cell():
    """An unscaled table cell is read in the declared scale only when one is given."""
    n, m = _one("$15.1 billion"), _one("15,068")
    assert numbers.matches(n, m, MILLION) is True
    assert numbers.matches(n, m, None) is False


def test_matches_explicit_scale_ignores_declared():
    """A cell with its own scale word is never also multiplied by the declared scale."""
    assert numbers.matches(_one("12 million"), _one("12 thousand"), MILLION) is False


@pytest.mark.parametrize(
    "a,b,expected",
    [
        ("14.2x", "14.20x", True),
        ("14.2x", "14.3x", False),
        ("20x", "20", False),
        ("20", "20x", False),
    ],
    ids=["equal_value", "different_value", "x_vs_plain", "plain_vs_x"],
)
def test_matches_x_unit(a, b, expected):
    """A multiple only matches a multiple of exactly the same value."""
    assert numbers.matches(_one(a), _one(b), None) is expected


def test_matches_percent_vs_plain_not_compared():
    """A percent matches a plain table cell of the same value."""
    assert numbers.matches(_one("36%"), _one("36"), None) is True


def test_matches_percent_ignores_declared_scale():
    """A percent compares at scale 1, so a declared table scale never changes it."""
    assert numbers.matches(_one("36%"), _one("36"), MILLION) is True


@pytest.mark.parametrize(
    "a,b,scale",
    [
        ("$2,023 million", "2023", MILLION),
        ("$14 million", "14%", MILLION),
        ("14,000,000", "14%", MILLION),
        ("14%", "$14 million", None),
    ],
    ids=[
        "year_cell_backs_amount",
        "percent_cell_backs_currency_amount",
        "percent_cell_backs_scaled_plain_amount",
        "currency_cell_backs_percent",
    ],
)
def test_matches_year_and_percent_cells_back_only_their_own_kind(a, b, scale):
    """A year backs only a year and a percent only a percent, with no currency or scale."""
    assert numbers.matches(_one(a), _one(b), scale) is False


# --- unsupported: accepted pairs --------------------------------------------------

ACCEPT = [
    ("2022-2023", "Apple sold units", "What about 2022-2023?", "year_range_needs_evidence"),
    ("INV-2023-0042", "invoice_number=INV-2023-0042", "", "carves_number_out_of_hyphen_label"),
    ("2022-2023", "fiscal 2022-2023 results", "", "hyphen_range_needs_verbatim_label"),
    ("$383.3 billion", "$383,285 million", "", "rounded_scale_conversion_missing"),
    ("$15.1 billion", "Revenue ($ in millions) | 15,068 |", "", "ignores_declared_scale"),
    ("36%", "| 36 | %", "", "compares_percent_unit_against_plain_cell"),
    ("0.97", "0.973", "", "ignores_decimals_tolerance"),
    ("March 15, 2023", "2023-03-15", "", "compares_date_text_not_value"),
    ("$2 billion", "2,000 million", "", "exact_scale_equality_missing"),
    ("14.2x", "14.2x", "", "rejects_equal_multiple"),
    ("(5)", "5", "", "keeps_parentheses_in_value"),
    ("3M", "3M Company reported", "", "no_verbatim_fallback"),
    ("2023", "no figures here", "In 2023 it grew", "question_cannot_support_year"),
    ("FY2023", "no figures here", "FY2023 outlook", "question_cannot_support_label"),
    ("Item 7A", "", "", "treats_item_as_number"),
    ("10-K", "", "", "treats_form_name_as_number"),
    ("Note 12", "", "", "treats_note_as_number"),
    ("Rule 10b5-1", "", "", "treats_rule_as_number"),
    ("[E1]", "", "", "treats_citation_marker_as_number"),
    ("$29,915 million", RD, "", "rejects_amount_in_declared_scale_table"),
    ("$29.9 billion", RD, "", "rejects_rounded_amount_in_declared_scale_table"),
    ("14%", RD, "", "rejects_percent_next_to_scaled_table"),
    ("2023", RD, "", "rejects_year_backed_by_year_cell"),
    (
        "four hundred billion",
        "sales of four hundred billion dollars",
        "",
        "rejects_same_run_in_evidence",
    ),
    ("Four Hundred Billion", "sales of four hundred billion", "", "compares_run_case_sensitively"),
    ("Ⅻ", "see Chapter Ⅻ", "", "rejects_roman_numeral_verbatim_in_evidence"),
    ("$³⁸³.³ billion", "$383,285 million", "", "reads_superscript_digits_as_text"),
    ("$383.​3 billion", "$383,285 million", "", "keeps_format_character_inside_number"),
    ("½", "one-half, written 1⁄2 in the table", "", "fraction_backed_by_same_folded_text"),
]


@pytest.mark.parametrize(
    "token,evidence,question",
    [(t, e, q) for t, e, q, _ in ACCEPT],
    ids=[i for *_, i in ACCEPT],
)
def test_supported_token_is_not_reported(token, evidence, question):
    """A token backed only by the evidence the rule names is supported."""
    evidence_texts = [evidence] if evidence else []
    assert numbers.unsupported(f"It was {token}", evidence_texts, question) == []


# --- unsupported: rejected pairs --------------------------------------------------

REJECT = [
    ("$12 million", ["12 months"], "", "applies_scale_to_evidence_cell"),
    ("36.5%", ["36"], "", "ignores_decimals"),
    ("$0.4 trillion", ["$383,285 million"], "", "ignores_sig_digit_exact_rule"),
    ("$999 billion", ["$383,285 million"], "", "accepts_any_scaled_value"),
    ("$2 billion", ["$2,100 million"], "", "ignores_sig_digit_rule"),
    (
        "12 million",
        ["(in millions) it sold 12 thousand units"],
        "",
        "uses_declared_scale_on_explicit",
    ),
    ("383B", ["Revenue was 5"], "", "accepts_B_suffix_without_evidence"),
    ("12bn", ["Revenue was 5"], "", "accepts_bn_suffix_without_evidence"),
    ("20x", ["20"], "", "ignores_x_unit"),
    ("20x", [], "", "accepts_multiple_without_evidence"),
    ("$900 billion", ["Apple sold units"], "Is $900 billion likely", "question_supports_number"),
    ("383B", ["Apple sold units"], "Is 383B likely", "question_supports_suffix_number"),
    ("Q3", ["Apple sold units"], "Which quarter", "label_needs_no_support"),
    ("3M", ["Apple"], "", "verbatim_fallback_without_substring"),
    ("March 15, 2023", ["Apple"], "On March 15, 2023", "question_supports_date"),
    ("4", ["late_amount=48210.75"], "", "verbatim_fallback_matches_inside_a_number"),
    ("36", ["1360 stores"], "", "verbatim_fallback_matches_digit_run"),
    ("Q3", ["Q34 outlook"], "", "label_matches_inside_a_longer_token"),
    ("383 B", ["383 stores"], "", "spaced_suffix_needs_scaled_evidence"),
    ("$900b", ["Apple sold units"], "Was revenue $900b?", "question_cannot_support_figure_label"),
    ("$2T", ["Apple sold units"], "Was revenue $2T?", "question_cannot_support_currency_label"),
    ("$900-billion", ["Apple sold units"], "Was revenue $900-billion?", "hyphen_scale_label"),
    ("900m", ["Apple sold units"], "Was revenue 900m?", "glued_scale_label_backed_by_question"),
    ("2T", ["Apple sold units"], "Was revenue 2T?", "trillion_letter_backed_by_question"),
    ("900-billion", ["Apple sold units"], "Was it 900-billion?", "hyphen_scale_without_currency"),
    ("900-950", ["Apple sold units"], "Was it 900-950 billion?", "digit_range_backed_by_question"),
    ("19", ["COVID-19 cases"], "", "verbatim_not_glued_by_hyphen"),
    ("12", ["See Note 12"], "", "verbatim_ignores_exempt_note"),
    ("$2,023 million", [RD], "", "year_cell_backs_amount"),
    ("$2.022 billion", [RD], "", "year_cell_backs_scaled_amount"),
    ("$14 million", [RD], "", "percent_cell_backs_currency_amount"),
    ("14 million", [RD], "", "percent_cell_backs_scaled_amount"),
    ("14,000,000", [RD], "", "percent_cell_backs_plain_amount"),
    ("2,021 percent", ["Fiscal 2021 results"], "", "year_cell_backs_percent"),
    ("14%", ["$14 million"], "", "currency_cell_backs_percent"),
    ("14%", ["14 million units"], "", "scaled_cell_backs_percent"),
    ("four hundred billion", ["Apple sold units"], "", "spelled_figure_needs_evidence"),
    (
        "nine hundred ninety-nine billion",
        ["$383,285 million"],
        "",
        "spelled_figure_matches_unrelated_digits",
    ),
    ("twenty-five", ["Apple sold units"], "", "two_word_run_without_scale_word"),
    ("twenty\u2010five", ["Apple sold units"], "", "run_split_at_unicode_hyphen"),
    ("twenty\u2013five", ["Apple sold units"], "", "run_split_at_en_dash"),
    ("million", ["Apple sold units"], "", "lone_scale_word_ignored"),
    ("Four Hundred", ["Apple sold units"], "", "run_in_capitals_ignored"),
    ("four hundred", ["four hundred thousand units"], "", "run_matched_as_prefix_of_longer_run"),
    ("hundred million", ["two hundred million units"], "", "run_matched_as_tail_of_longer_run"),
    (
        "four hundred billion",
        ["Apple sold units"],
        "Was it four hundred billion?",
        "question_supports_run",
    ),
    ("Ⅿ", ["Apple sold units"], "", "roman_numeral_turned_into_letter"),
    ("Ⅿ", ["Apple sold units"], "Was it Ⅿ?", "question_supports_roman_numeral"),
    ("三", ["Apple sold units"], "Was it 三?", "question_supports_numeric_character"),
]


def test_fraction_is_one_label_backed_only_by_the_same_text():
    """A vulgar fraction is reported as one folded label, not as the numbers 1 and 2."""
    evidence = ["Level 1 inputs and Level 2 inputs"]
    assert numbers.unsupported("It was ½", evidence, "") == ["1⁄2"]


@pytest.mark.parametrize(
    "token,evidence,question",
    [(t, e, q) for t, e, q, _ in REJECT],
    ids=[i for *_, i in REJECT],
)
def test_unsupported_token_is_reported(token, evidence, question):
    """A token the evidence does not back is returned as written."""
    assert numbers.unsupported(f"It was {token}", evidence, question) == [token]


# --- unsupported: years, labels, order --------------------------------------------


def test_year_supported_by_iso_date_in_evidence():
    """The four digits of a year inside an ISO date in evidence support the year."""
    assert numbers.unsupported("In 2023", ["Period ended 2023-12-31"], "") == []


def test_year_needs_digit_boundaries():
    """A year inside a longer digit run is not supported."""
    assert numbers.unsupported("In 2023", ["code 120234"], "") == ["2023"]


def test_year_in_evidence_does_not_back_an_amount():
    """An evidence year never backs a non-year amount."""
    assert numbers.unsupported("It was 2,023", ["Units 2023"], "") == ["2,023"]


@pytest.mark.parametrize(
    "token,evidence",
    [
        ("$³⁸³ billion", ["Apple sold units"]),
        ("$⑨⑨⑨ billion", ["$383,285 million"]),
        ("½", ["Apple sold units"]),
        ("$Ⅺ billion", ["Apple sold units"]),
        ("三", ["Apple sold units"]),
    ],
    ids=[
        "superscript_digits_ignored",
        "circled_digits_ignored",
        "vulgar_fraction_ignored",
        "roman_numeral_amount_ignored",
        "cjk_numeral_ignored",
    ],
)
def test_normalized_forms_are_reported(token, evidence):
    """A figure written in special digit forms is read, checked and reported."""
    assert numbers.unsupported(f"It was {token}", evidence, "") != []


PROSE = [
    "one of the largest",
    "a second quarter",
    "one-time charge",
    "the two segments",
    "one or two stores",
    "millions of customers",
    "hundreds of stores",
    "someone often",
]


@pytest.mark.parametrize("phrase", PROSE, ids=[p.replace(" ", "_") for p in PROSE])
def test_ordinary_prose_is_not_a_figure(phrase):
    """Common words that look like number words are never flagged."""
    assert numbers.unsupported(f"It was {phrase}", ["Apple sold units"], "") == []
    assert numbers.extract(phrase).labels == ()


def test_label_supported_case_insensitively_by_evidence():
    """A label is supported when it is a casefolded substring of the evidence."""
    assert numbers.unsupported("In Q3", ["q3 results were strong"], "") == []


def test_unsupported_returns_tokens_in_text_order():
    """Several unsupported tokens come back in the order of the sentence."""
    assert numbers.unsupported("Sold 7 and 9 units in Q3", ["nothing"], "") == ["7", "9", "Q3"]


def test_unsupported_date_matches_by_date_value():
    """A date in another written form but the same day is supported."""
    assert numbers.unsupported("On 15 March 2023", ["Filed Mar 15, 2023"], "") == []


# --- module size ------------------------------------------------------------------

MODULE_LINE_CAP = 400
ORCHESTRATOR_DIR = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("module", ["numbers.py", "date_tokens.py"])
def test_module_stays_within_line_cap(module):
    """The number and date modules each exist and stay within the module line cap."""
    path = ORCHESTRATOR_DIR / module
    assert path.is_file()
    assert len(path.read_text(encoding="utf-8").splitlines()) <= MODULE_LINE_CAP
