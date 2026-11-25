"""Calendar dates as written in a text: ISO dates, "March 15, 2023" and "15 March 2023"."""

from __future__ import annotations

import datetime
import re
from dataclasses import dataclass

_MONTH_NAMES = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_MONTH_RE = (
    r"(?P<mon>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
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


@dataclass(frozen=True)
class DateToken:
    """A calendar date as written in a text."""

    raw: str
    start: int
    value: datetime.date


def blank(match: re.Match[str]) -> str:
    """Replace a match by as many spaces, so later offsets stay the same."""
    return " " * len(match.group(0))


def _to_date(match: re.Match[str]) -> datetime.date | None:
    mon = match["mon"]
    month = int(mon) if mon.isdigit() else _MONTH_NAMES.index(mon[:3].casefold()) + 1
    try:
        return datetime.date(int(match["year"]), month, int(match["day"]))
    except ValueError:
        return None


def take_dates(text: str) -> tuple[list[DateToken], str]:
    """Return the dates of a text in text order, and the text with each date blanked."""
    found: list[DateToken] = []

    def repl(match: re.Match[str]) -> str:
        value = _to_date(match)
        if value is None:
            return match.group(0)
        found.append(DateToken(match.group(0), match.start(), value))
        return blank(match)

    for pattern in _DATE_PATTERNS:
        text = pattern.sub(repl, text)
    return sorted(found, key=lambda d: d.start), text
