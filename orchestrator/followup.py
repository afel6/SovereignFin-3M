"""Tell a reply to "Which company do you mean?" from a question of its own."""

import re

from orchestrator import entities

# ponytail: a fixed word list; an LLM intent check if replies get more varied.
FILLER_WORDS = frozenset(
    "a an the and or for of in at on to with about what how i im m mean meant it its s is was "
    "company one please ok okay yes yeah sure so then that this thanks thank you inc corp "
    "corporation co ltd plc llc called named".split()
)
_WORD = re.compile(r"[^\W_]+")


def _words(text: str) -> list[str]:
    return _WORD.findall(text.casefold())


def _company_words(turn: str) -> set[str]:
    """Words of the companies the turn names, plus every ticker.

    A bare ticker such as "AAPL" is a reply: the linker leaves an all-capitals text unlinked, but
    the joined question links it.
    """
    tickers = set(entities.link(turn).tickers)
    found: set[str] = set()
    for company in entities.companies():
        found.update(_words(company.ticker))
        if company.ticker in tickers:
            for name in (company.company_name, *company.aliases):
                found.update(_words(name))
    return found


def answers_clarify(turn: str) -> bool:
    """True when the turn only names a company (with filler words or a year)."""
    known = _company_words(turn) | FILLER_WORDS
    return all(word in known or word.isdigit() for word in _words(turn))
