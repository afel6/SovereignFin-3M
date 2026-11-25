"""Number grounding for answers: every figure, date and label in a sentence must be backed by
the evidence text it cites.

The checker is conservative. A token it cannot parse, or cannot find in the evidence, is
reported as unsupported, so an answer is only accepted when every number in it is traceable.
Every text is read in its NFKC form without format characters, so superscript, circled or
full-width digits count as digits; Roman numeral characters stay as written and count as
numerals. Number words count as a figure when they hold a scale word (hundred, thousand,
million, billion, trillion, dozen) or when two or more stand together ("ninety-nine").
All value arithmetic uses Decimal.
"""

from __future__ import annotations

import datetime
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache

ONE = Decimal(1)
THOUSAND = Decimal(10**3)
MILLION = Decimal(10**6)
BILLION = Decimal(10**9)
TRILLION = Decimal(10**12)

TOLERANCE_FACTOR = Decimal("0.5")  # half a unit in the last written digit
MIN_TOLERANCE_SIG_DIGITS = 2  # fewer significant digits must match exactly
YEAR_MIN = 1900
YEAR_MAX = 2099
YEAR_DIGITS = 4

UNIT_PERCENT = "%"
UNIT_TIMES = "x"
CURRENCY_SIGNS = "$€£¥"
FORMAT_CATEGORY = "Cf"
ASCII_DIGITS = frozenset("0123456789")
MIN_RUN_WORDS = 2  # a run of plain number words this long reads as a figure

# Scale words and suffixes, keyed by their casefolded singular form.
_SCALE_WORDS: dict[str, Decimal] = {
    "thousand": THOUSAND,
    "million": MILLION,
    "billion": BILLION,
    "trillion": TRILLION,
    "bn": BILLION,
    "mm": MILLION,
    "k": THOUSAND,
    "m": MILLION,
    "b": BILLION,
}
_PERCENT_WORDS = frozenset({"%", "percent", "per cent"})
_DECLARED_SCALES: dict[str, Decimal] = {
    "thousands": THOUSAND,
    "millions": MILLION,
    "billions": BILLION,
}

_MONTH_NAMES = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_MONTH_RE = (
    r"(?P<mon>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)

# NFKC turns the Roman numeral characters into plain letters ("Ⅿ" -> "M"), so they stay as written.
_ROMAN_NUMERALS_RE = re.compile("([Ⅰ-ⅿ]+)")
_SMALL_NUMBER_WORDS = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty "
    "ninety"
).split()
_MAGNITUDE_WORDS = frozenset({"hundred", "thousand", "million", "billion", "trillion", "dozen"})
_NUMBER_WORD = "(?:" + "|".join([*_SMALL_NUMBER_WORDS, *_MAGNITUDE_WORDS]) + ")(?![a-z])"
_NUMBER_WORD_RE = re.compile(_NUMBER_WORD, re.IGNORECASE)
# A run of number words joined by spaces, hyphens or an en dash; "900-billion" stays one
# hyphen-joined label.
_WORD_RUN_RE = re.compile(
    rf"(?<!\w)(?<!\d-){_NUMBER_WORD}(?:(?:\s+|[-\u2010-\u2013]){_NUMBER_WORD})*", re.IGNORECASE
)

_CITATION_RE = re.compile(r"\[E\d+\]")
_EXEMPT_RE = re.compile(
    r"\b(?:10-K|10-Q|8-K)\b"
    r"|\bItem\s+\d+[A-Z]?(?!\w)"
    r"|\bNote\s+\d+(?!\w)"
    r"|\bRule\s+10b5-1(?!\w)",
    re.IGNORECASE,
)
_DATE_PATTERNS = (
    re.compile(r"(?<!\d)(?P<year>\d{4})-(?P<mon>\d{2})-(?P<day>\d{2})(?!\d)"),
    re.compile(
        r"(?<![A-Za-z])" + _MONTH_RE + r"\.?\s+(?P<day>\d{1,2}),?\s+(?P<year>\d{4})(?!\w)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?<![\w.])(?P<day>\d{1,2})\s+" + _MONTH_RE + r"\.?,?\s+(?P<year>\d{4})(?!\w)",
        re.IGNORECASE,
    ),
)
# A digit run glued to a fraction slash ("1⁄2", the NFKC form of "½") or to "&" and a word
# ("M&A") is not a number.
_NUMBER_RE = re.compile(
    r"""
    (?<![\w.\u2044])(?<!\w-)
    (?P<open>\()?
    (?P<cur>[$€£¥]\ ?)?
    (?P<digits>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)
    (?P<suf>
        \s?(?:%|(?i:percent|per\ cent|thousands?|millions?|billions?|trillions?|bn|mm))
        |\ ?[KkMBx]
    )?
    (?(open)\))
    (?!\w|[.,]\d|-\w|&\w|\u2044)
    """,
    re.VERBOSE,
)
_DECLARED_RE = re.compile(r"\bin\s+(thousands|millions|billions)\b")
_LABEL_STRIP = ".,;:!?()[]{}\"'‘’“”"
_DIGIT_RUN_RE = re.compile(r"\d+")
_CURRENCY_OR_PERCENT_RE = re.compile(r"[$€£¥%]")
_FIGURE_LABEL_RE = re.compile(
    r"[0-9][0-9,.]*(?:-?(?:k|m|b|t|bn|mm|x|thousand|million|billion|trillion)s?)?"
)


@dataclass(frozen=True)
class Number:
    """A numeric figure as written in a text."""

    raw: str
    start: int
    value: Decimal
    scale: Decimal
    explicit_scale: bool
    decimals: int
    sig_digits: int
    unit: str
    is_year: bool
    currency: bool


@dataclass(frozen=True)
class DateToken:
    """A calendar date as written in a text."""

    raw: str
    start: int
    value: datetime.date


@dataclass(frozen=True)
class Tokens:
    """The numbers, dates, number-word runs and other numeral-bearing labels of a text."""

    numbers: tuple[Number, ...]
    dates: tuple[DateToken, ...]
    labels: tuple[str, ...]


def _blank(match: re.Match[str]) -> str:
    return " " * len(match.group(0))


def _to_date(match: re.Match[str]) -> datetime.date | None:
    mon = match["mon"]
    month = int(mon) if mon.isdigit() else _MONTH_NAMES.index(mon[:3].casefold()) + 1
    try:
        return datetime.date(int(match["year"]), month, int(match["day"]))
    except ValueError:
        return None


def _take_dates(text: str) -> tuple[list[DateToken], str]:
    found: list[DateToken] = []

    def repl(match: re.Match[str]) -> str:
        value = _to_date(match)
        if value is None:
            return match.group(0)
        found.append(DateToken(match.group(0), match.start(), value))
        return _blank(match)

    for pattern in _DATE_PATTERNS:
        text = pattern.sub(repl, text)
    return sorted(found, key=lambda d: d.start), text


def _sig_digits(clean: str) -> int:
    digits = clean.replace(".", "").lstrip("0")
    if "." not in clean:
        digits = digits.rstrip("0")
    return max(len(digits), 1)


def _number(match: re.Match[str]) -> Number:
    digits = match["digits"]
    clean = digits.replace(",", "")
    value = Decimal(clean)
    suffix = " ".join((match["suf"] or "").split()).casefold()
    suffix = suffix.removesuffix("s")
    unit = ""
    if suffix in _PERCENT_WORDS:
        unit = UNIT_PERCENT
    elif suffix == UNIT_TIMES:
        unit = UNIT_TIMES
    scale = _SCALE_WORDS.get(suffix)
    is_year = (
        len(digits) == YEAR_DIGITS
        and digits.isdigit()
        and not match["cur"]
        and not suffix
        and YEAR_MIN <= value <= YEAR_MAX
    )
    return Number(
        raw=match.group(0),
        start=match.start(),
        value=value,
        scale=scale or ONE,
        explicit_scale=scale is not None,
        decimals=len(clean.split(".")[1]) if "." in clean else 0,
        sig_digits=_sig_digits(clean),
        unit=unit,
        is_year=is_year,
        currency=match["cur"] is not None,
    )


def _take_numbers(text: str) -> tuple[list[Number], str]:
    found: list[Number] = []

    def repl(match: re.Match[str]) -> str:
        found.append(_number(match))
        return _blank(match)

    return found, _NUMBER_RE.sub(repl, text)


def _is_word_figure(run: str) -> bool:
    words = [w.casefold() for w in _NUMBER_WORD_RE.findall(run)]
    return len(words) >= MIN_RUN_WORDS or any(w in _MAGNITUDE_WORDS for w in words)


def _take_word_runs(text: str) -> tuple[list[str], str]:
    found: list[str] = []

    def repl(match: re.Match[str]) -> str:
        if not _is_word_figure(match.group(0)):
            return match.group(0)
        found.append(match.group(0))
        return _blank(match)

    return found, _WORD_RUN_RE.sub(repl, text)


def _labels(text: str) -> tuple[str, ...]:
    tokens = (word.strip(_LABEL_STRIP) for word in text.split())
    return tuple(t for t in tokens if any(c.isnumeric() for c in t))


@lru_cache(maxsize=512)
def fold(text: str) -> str:
    """Return the text as the checks read it: NFKC, without format characters.

    Roman numeral characters stay as written, so they remain numerals.
    """
    kept = "".join(c for c in text if unicodedata.category(c) != FORMAT_CATEGORY)
    parts = _ROMAN_NUMERALS_RE.split(kept)
    return "".join(p if i % 2 else unicodedata.normalize("NFKC", p) for i, p in enumerate(parts))


@lru_cache(maxsize=512)
def extract(text: str) -> Tokens:
    """Find the numbers, dates, number-word runs and other numeral-bearing labels in a text.

    Positions are offsets in fold(text).
    """
    work = _CITATION_RE.sub(_blank, fold(text))
    work = _EXEMPT_RE.sub(_blank, work)
    dates, work = _take_dates(work)
    numbers, work = _take_numbers(work)
    runs, work = _take_word_runs(work)
    return Tokens(tuple(numbers), tuple(dates), (*runs, *_labels(work)))


@lru_cache(maxsize=512)
def declared_scale(text: str) -> Decimal | None:
    """Return the scale a table declares ("in millions"), or None."""
    found = _DECLARED_RE.search(fold(text).casefold())
    return _DECLARED_SCALES[found.group(1)] if found else None


def _tolerance(n: Number) -> Decimal:
    return TOLERANCE_FACTOR * Decimal(10) ** (-n.decimals) * n.scale


def _is_amount(n: Number) -> bool:
    return n.currency or n.explicit_scale


def matches(n: Number, m: Number, declared: Decimal | None) -> bool:
    """Tell whether figure n of a sentence is backed by figure m of the evidence.

    An evidence year backs no figure here (years are matched as years), and a percent never
    backs an amount with a currency sign or a scale, nor the reverse.
    """
    target = n.value * n.scale
    if n.unit == UNIT_TIMES or m.unit == UNIT_TIMES:
        return n.unit == m.unit and target == m.value * m.scale
    if m.is_year:
        return False
    percent = UNIT_PERCENT in (n.unit, m.unit)
    if (m.unit == UNIT_PERCENT and _is_amount(n)) or (n.unit == UNIT_PERCENT and _is_amount(m)):
        return False
    if m.explicit_scale:
        m_scales = {m.scale}
    else:
        m_scales = {ONE} if declared is None or percent else {ONE, declared}
    for scale in m_scales:
        evidence_value = m.value * scale
        if n.sig_digits < MIN_TOLERANCE_SIG_DIGITS:
            if target == evidence_value:
                return True
        elif abs(target - evidence_value) <= _tolerance(n):
            return True
    return False


@dataclass(frozen=True)
class _Evidence:
    folded: str
    plain: str  # casefolded text with form, item, note and rule references blanked
    tokens: Tokens
    declared: Decimal | None


def _evidence(text: str) -> _Evidence:
    folded = fold(text)
    return _Evidence(
        folded.casefold(),
        _EXEMPT_RE.sub(_blank, folded).casefold(),
        extract(text),
        declared_scale(text),
    )


def has_year(year: int | str, text: str) -> bool:
    """Tell whether a four-digit year stands in a text, not inside a longer digit run."""
    return re.search(rf"(?<!\d){year}(?!\d)", text) is not None


def _verbatim(token: str, folded: str) -> bool:
    """Tell whether a casefolded token stands on its own in a casefolded text.

    A match glued to a word by a hyphen ("19" in "covid-19") does not count.
    """
    pattern = rf"(?<![0-9a-z.,])(?<![0-9a-z]-){re.escape(token)}(?![0-9a-z]|[.,][0-9])(?!-[0-9a-z])"
    return re.search(pattern, folded) is not None


def _figure_shaped(label: str) -> bool:
    """Tell whether a label reads like an amount ("$900b", "900-billion", "50%", "900-950")."""
    if _CURRENCY_OR_PERCENT_RE.search(label):
        return True
    if any(c.isnumeric() and c not in ASCII_DIGITS for c in label):
        return True
    if _FIGURE_LABEL_RE.fullmatch(label.casefold()) is not None:
        return True
    if any(c.isalpha() for c in label):
        return False
    runs = _DIGIT_RUN_RE.findall(label)
    return not all(len(r) == YEAR_DIGITS and YEAR_MIN <= int(r) <= YEAR_MAX for r in runs)


def _number_supported(n: Number, evidence: Sequence[_Evidence], question: str) -> bool:
    if n.is_year:
        year = str(int(n.value))
        return has_year(year, question) or any(has_year(year, e.folded) for e in evidence)
    raw = n.raw.casefold()
    return any(
        _verbatim(raw, e.plain) or any(matches(n, m, e.declared) for m in e.tokens.numbers)
        for e in evidence
    )


def _date_supported(d: DateToken, evidence: Sequence[_Evidence]) -> bool:
    raw = d.raw.casefold()
    return any(
        _verbatim(raw, e.plain) or any(d.value == x.value for x in e.tokens.dates) for e in evidence
    )


def _label_supported(label: str, evidence: Sequence[_Evidence], question: str) -> bool:
    folded = label.casefold()
    if _WORD_RUN_RE.fullmatch(label):
        # The whole run must be an evidence run: "four hundred" is not "four hundred thousand".
        return any(folded == other.casefold() for e in evidence for other in e.tokens.labels)
    if not _figure_shaped(label) and _verbatim(folded, question.casefold()):
        return True
    return any(_verbatim(folded, e.plain) for e in evidence)


def unsupported(sentence: str, evidence_texts: Sequence[str], question: str) -> list[str]:
    """List the tokens of a sentence that no cited evidence text backs, in text order.

    An empty list means every number, date and label in the sentence is supported. All three
    texts are read in their folded form, and tokens are reported as they stand there.
    """
    sentence = fold(sentence)
    question = fold(question)
    tokens = extract(sentence)
    evidence = [_evidence(t) for t in evidence_texts]
    bad: list[tuple[int, str]] = []
    bad.extend(
        (n.start, n.raw) for n in tokens.numbers if not _number_supported(n, evidence, question)
    )
    bad.extend((d.start, d.raw) for d in tokens.dates if not _date_supported(d, evidence))
    for label in tokens.labels:
        if not _label_supported(label, evidence, question):
            position = sentence.find(label)
            bad.append((position if position >= 0 else len(sentence), label))
    return [raw for _, raw in sorted(bad, key=lambda item: item[0])]
