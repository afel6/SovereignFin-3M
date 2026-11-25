"""Ticker linking: which companies a piece of text names, and whether a name is known."""

import pytest

from orchestrator import entities


def tickers(text: str) -> tuple[str, ...]:
    return entities.link(text).tickers


NO_TICKERS: tuple[str, ...] = ()

LINK_CASES = [
    pytest.param("Apple's revenue", ("AAPL",), id="no_possessive_boundary_apple"),
    pytest.param("apple", ("AAPL",), id="casefold_alias_not_applied"),
    pytest.param("the alphabet", NO_TICKERS, id="casefolds_case_sensitive_alias_alphabet"),
    pytest.param("delta of", NO_TICKERS, id="casefolds_case_sensitive_alias_delta"),
    pytest.param("Alphabet", ("GOOGL",), id="case_sensitive_alias_never_matches"),
    pytest.param("Google", ("GOOGL",), id="second_alias_ignored"),
    pytest.param("delta air lines", ("DAL",), id="long_alias_requires_exact_case"),
    pytest.param("AT&T", ("T",), id="punctuation_alias_dropped"),
    pytest.param("$F", ("F",), id="dollar_one_letter_symbol_missed"),
    pytest.param("$V", ("V",), id="dollar_one_letter_symbol_v_missed"),
    pytest.param("F", NO_TICKERS, id="bare_one_letter_symbol_f"),
    pytest.param("T", NO_TICKERS, id="bare_one_letter_symbol_t"),
    pytest.param("V", NO_TICKERS, id="bare_one_letter_symbol_v"),
    pytest.param("Ford", ("F",), id="company_alias_for_one_letter_symbol_missed"),
    pytest.param("Visa", ("V",), id="capitalised_visa_missed"),
    pytest.param("visa", NO_TICKERS, id="casefolds_case_sensitive_alias_visa"),
    pytest.param("Class BRK.A shares", ("BRK-A",), id="dot_not_read_as_dash"),
    pytest.param("WHAT DID BRK.A EARN", (), id="all_caps_dash_symbol_without_dollar"),
    pytest.param("Class BRK-A shares", ("BRK-A",), id="dash_symbol_missed"),
    pytest.param("$BRK.A", ("BRK-A",), id="dollar_prefix_with_dot_missed"),
    pytest.param("WHAT DID AAPL REPORT", NO_TICKERS, id="ignores_all_caps_rule"),
    pytest.param("WHAT DID $AAPL REPORT", ("AAPL",), id="dollar_symbol_in_all_caps_missed"),
    pytest.param("WHAT DID APPLE REPORT", ("AAPL",), id="all_caps_name_not_casefolded"),
    pytest.param("Revenue (AAPL)", ("AAPL",), id="symbol_beside_parenthesis_missed"),
    pytest.param("I hold AAPL.", ("AAPL",), id="symbol_before_period_missed"),
    pytest.param("Tesla and Apple", ("TSLA", "AAPL"), id="position_order_ignored"),
    pytest.param("Apple and AAPL", ("AAPL",), id="duplicate_ticker_not_merged"),
    pytest.param("pineapple", NO_TICKERS, id="no_boundary_check"),
    pytest.param("AAPLX", NO_TICKERS, id="no_trailing_boundary_on_symbol"),
    pytest.param("aapl", NO_TICKERS, id="symbol_matched_case_insensitive"),
    pytest.param("metadata", NO_TICKERS, id="casefolded_meta_inside_word"),
    pytest.param("Metaverse", NO_TICKERS, id="case_sensitive_alias_without_boundary"),
    pytest.param("Meta's", ("META",), id="case_sensitive_alias_possessive_rejected"),
    pytest.param("Meta", ("META",), id="meta_alias_missed"),
    pytest.param("HPE", ("HPE",), id="hp_matches_inside_hpe"),
    pytest.param("HP printers", ("HPQ",), id="hp_alias_missed"),
    pytest.param("HP Inc.", ("HPQ",), id="hp_inc_name_missed"),
    pytest.param("ICE futures", ("ICE",), id="ice_alias_missed"),
    pytest.param("ice cream", NO_TICKERS, id="casefolds_case_sensitive_alias_ice"),
    pytest.param("Johnson & Johnson", ("JNJ",), id="ampersand_name_missed"),
    pytest.param("J&J", ("JNJ",), id="ampersand_short_alias_missed"),
    pytest.param("Bank of America", ("BAC",), id="multi_word_alias_missed"),
    pytest.param("Straße Tesla and Apple", ("TSLA", "AAPL"), id="casefold_length_shifts_positions"),
    pytest.param("Berkshire Hathaway", ("BRK-A",), id="alias_of_dash_symbol_missed"),
    pytest.param("Apple, Tesla and Apple again", ("AAPL", "TSLA"), id="later_mention_reorders"),
]


@pytest.mark.parametrize(("text", "expected"), LINK_CASES)
def test_link_finds_companies_in_first_mention_order(text, expected):
    """Names, aliases and symbols resolve under the boundary and case rules."""
    assert tickers(text) == expected


def test_link_keeps_three_tickers_and_flags_truncation():
    """More than three distinct companies keep the first three and set truncated."""
    linked = entities.link("Apple, Microsoft, Tesla and Nvidia")
    assert linked.tickers == ("AAPL", "MSFT", "TSLA")
    assert linked.truncated is True


def test_link_exactly_three_is_not_truncated():
    """Three distinct companies are all kept and truncated stays False."""
    linked = entities.link("Apple, Microsoft and Tesla")
    assert linked.tickers == ("AAPL", "MSFT", "TSLA")
    assert linked.truncated is False


def test_link_unmatched_text_is_empty_and_not_truncated():
    """Text naming nothing gives no tickers and no truncation."""
    linked = entities.link("What was total revenue?")
    assert linked.tickers == ()
    assert linked.truncated is False


RESOLVES_CASES = [
    pytest.param("Zorblax Corp", False, id="unknown_company_resolves"),
    pytest.param("Apple Inc.", True, id="company_name_with_suffix_missed"),
    pytest.param("Visa Inc.", True, id="company_name_equals_casefolded"),
    pytest.param("apple", True, id="alias_lookup_case_sensitive"),
    pytest.param("$AAPL", True, id="dollar_symbol_missed"),
    pytest.param("brk.a", True, id="lowercase_dotted_symbol_missed"),
]


@pytest.mark.parametrize(("name", "expected"), RESOLVES_CASES)
def test_resolves_known_and_unknown_names(name, expected):
    """A name resolves when it is a symbol, alias or company name in any spelling."""
    assert entities.resolves(name) is expected


UNKNOWN_CASES = [
    pytest.param(
        "Zorblax Corp revenue 2023",
        ["Zorblax Corp"],
        ["Zorblax Corp"],
        id="unknown_name_not_reported",
    ),
    pytest.param(
        "Zorblax Corp revenue 2023",
        ["zorblax corp"],
        [],
        id="substring_check_case_insensitive",
    ),
    pytest.param(
        "Apple Inc. revenue",
        ["Apple Inc."],
        [],
        id="resolving_name_reported",
    ),
    pytest.param(
        "Zorblax Corp and Zorblax Corp",
        ["Zorblax Corp", "Zorblax Corp"],
        ["Zorblax Corp"],
        id="duplicates_not_removed",
    ),
    pytest.param(
        "Zorblax Corp and Quuxo Ltd",
        ["Quuxo Ltd", "Zorblax Corp"],
        ["Quuxo Ltd", "Zorblax Corp"],
        id="input_order_not_kept",
    ),
    pytest.param(
        "anything at all",
        ["", "   "],
        [],
        id="blank_name_reported",
    ),
]


@pytest.mark.parametrize(("question", "names", "expected"), UNKNOWN_CASES)
def test_unknown_names(question, names, expected):
    """Only non-blank, unresolved names written in the question come back, once each."""
    assert entities.unknown_names(question, names) == expected


STRIP_CASES = [
    pytest.param("Apple Inc.", "apple", id="trailing_dot_suffix_kept"),
    pytest.param("Zorblax Corp", "zorblax", id="corp_suffix_kept"),
    pytest.param("Corp", "corp", id="strips_name_that_is_only_a_suffix"),
    pytest.param("  Foo, Inc  ", "foo", id="comma_or_padding_not_handled"),
    pytest.param("Foo Holdings", "foo holdings", id="strips_unlisted_suffix"),
    pytest.param("Bar Co Ltd", "bar co", id="strips_more_than_one_suffix"),
]


@pytest.mark.parametrize(("name", "expected"), STRIP_CASES)
def test_strip_suffix(name, expected):
    """The name is casefolded and loses one trailing corporate suffix."""
    assert entities.strip_suffix(name) == expected


NAMED_CASES = [
    pytest.param(
        "Northwind Logistics Inc.",
        ["vendor_name=Northwind Logistics"],
        True,
        id="suffix_not_stripped_before_search",
    ),
    pytest.param(
        "Zorblax Corp",
        ["Apple total net sales"],
        False,
        id="always_true",
    ),
    pytest.param(
        "Northwind Logistics",
        ["VENDOR NORTHWIND LOGISTICS"],
        True,
        id="text_not_casefolded",
    ),
    pytest.param("Corp", ["x"], False, id="empty_stem_accepted"),
]


@pytest.mark.parametrize(("name", "texts", "expected"), NAMED_CASES)
def test_named_in(name, texts, expected):
    """A name counts when its suffix-free casefolded form appears in a text."""
    assert entities.named_in(name, texts) is expected


def test_companies_lists_reference_rows_in_file_order():
    """The reference list has 69 companies, starting with AAPL and ending with WMT."""
    rows = entities.companies()
    assert len(rows) == 69
    assert rows[0].ticker == "AAPL"
    assert rows[-1].ticker == "WMT"


def test_companies_brk_a_carries_its_aliases():
    """BRK-A is listed with Berkshire Hathaway and Berkshire as aliases."""
    brk = next(c for c in entities.companies() if c.ticker == "BRK-A")
    assert brk.company_name == "Berkshire Hathaway Inc."
    assert brk.aliases == ("Berkshire Hathaway", "Berkshire")


def test_companies_is_cached():
    """Repeated calls return the same loaded tuple."""
    assert entities.companies() is entities.companies()


def test_public_limits():
    """The documented limits are exposed."""
    assert entities.MAX_TICKERS == 3
    assert entities.MIN_BARE_SYMBOL_CHARS == 2
    assert "Visa" in entities.CASE_SENSITIVE_ALIASES
