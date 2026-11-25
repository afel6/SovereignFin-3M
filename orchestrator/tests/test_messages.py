"""Fixed reply texts: no digit, brace or secret-sounding word; warning codes match names."""

import pytest

from orchestrator import messages

MAX_TEXT_CHARS = 300
FORBIDDEN_WORDS = ("password", "key", "postgres")
TEXT_NAMES = (
    "REFUSED",
    "NOT_FOUND",
    "CLARIFY",
    "PERIOD_NOT_COVERED",
    "UNKNOWN_COMPANY",
    "YEAR_NOT_COVERED",
)
WARNING_NAMES = sorted(n for n in vars(messages) if n.startswith("W_"))


def test_texts_holds_exactly_the_six_fixed_texts() -> None:
    """TEXTS lists every fixed reply and nothing else."""
    assert messages.TEXTS == tuple(getattr(messages, name) for name in TEXT_NAMES)


@pytest.mark.parametrize("text", messages.TEXTS)
def test_text_has_no_digit(text: str) -> None:
    assert not any(ch.isdigit() for ch in text)


@pytest.mark.parametrize("text", messages.TEXTS)
def test_text_has_no_brace(text: str) -> None:
    assert "{" not in text
    assert "}" not in text


@pytest.mark.parametrize("word", FORBIDDEN_WORDS)
@pytest.mark.parametrize("text", messages.TEXTS)
def test_text_has_no_secret_sounding_word(text: str, word: str) -> None:
    assert word not in text.casefold()


@pytest.mark.parametrize("text", messages.TEXTS)
def test_text_is_short_and_not_empty(text: str) -> None:
    assert 0 < len(text) <= MAX_TEXT_CHARS


def test_warning_codes_exist() -> None:
    """The warning constants are present, so the name check below is not vacuous."""
    assert len(WARNING_NAMES) >= 1


@pytest.mark.parametrize("name", WARNING_NAMES)
def test_warning_code_equals_its_name_without_prefix(name: str) -> None:
    assert getattr(messages, name) == name.removeprefix("W_")
