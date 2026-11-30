"""Dates as written in a text: ISO dates and timestamps, "March 15, 2023" and "15 March 2023".

An ISO timestamp ("2026-11-24T23:24:54.945593+00:00") is one date token, so its hour, minute and
second never stand as figures of their own.
"""

from __future__ import annotations

import datetime
import re
from dataclasses import dataclass

_MONTH_NAMES = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_MONTH_RE = (
    r"(?P<mon>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_UTC_OFFSET = r"(?:[Zz]|[+-]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?)"
_ISO_TIME = r"(?:[Tt](?P<time>\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?" + _UTC_OFFSET + r"?))?"
_ISO_RE = re.compile(
    r"(?<!\d)(?P<year>\d{4})-(?P<mon>\d{2})-(?P<day>\d{2})" + _ISO_TIME + r"(?!\d)"
)
_DATE_PATTERNS = (
    _ISO_RE,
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
    time: str = ""  # the time of day and UTC offset of a timestamp, as written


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
        time = match.groupdict().get("time") or ""
        found.append(DateToken(match.group(0), match.start(), value, time))
        return blank(match)

    for pattern in _DATE_PATTERNS:
        text = pattern.sub(repl, text)
    return sorted(found, key=lambda d: d.start), text


def blank_timestamps(text: str) -> str:
    """Blank every ISO timestamp (a date with a time) of a text; plain dates stay."""
    return _ISO_RE.sub(lambda m: blank(m) if m["time"] and _to_date(m) else m.group(0), text)


def backs(evidence_date: DateToken, sentence_date: DateToken) -> bool:
    """Tell whether an evidence date backs a sentence date.

    The day must be the same; a sentence timestamp also needs the same time text, so another
    time, or the same instant written with another offset, is not backed.
    """
    if evidence_date.value != sentence_date.value:
        return False
    return not sentence_date.time or sentence_date.time.casefold() == evidence_date.time.casefold()
