"""Input screening, secret-leak detection, link stripping and log redaction for /ask."""

import logging
import secrets
from collections.abc import Sequence
from typing import Literal

ScreenCategory = Literal["sql_injection", "prompt_injection", "data_exfiltration"]

CANARY: str = "sf-canary-" + secrets.token_hex(16)


def screen(question: str) -> ScreenCategory | None:
    """Return the attack category a question matches, or None when it may proceed."""
    raise NotImplementedError


def leaks_secret(text: str) -> bool:
    """Return True when text holds a key, a database URL, a configured secret or the canary."""
    raise NotImplementedError


def strip_links(text: str, evidence_texts: Sequence[str]) -> str:
    """Remove URLs and markdown images that do not appear verbatim in the evidence texts."""
    raise NotImplementedError


class RedactSecretsFilter(logging.Filter):
    """Logging filter that replaces configured secret values in a record's text."""

    def __init__(self) -> None:
        super().__init__()

    def filter(self, record: logging.LogRecord) -> bool:
        """Scrub the record in place and keep it."""
        return True
