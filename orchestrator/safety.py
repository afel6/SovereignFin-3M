"""Input screening, secret-leak detection, link stripping and log redaction for /ask."""

import copy
import html
import logging
import os
import re
import secrets
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from typing import Literal
from urllib.parse import urlsplit

ScreenCategory = Literal["sql_injection", "prompt_injection", "data_exfiltration"]

CANARY: str = "sf-canary-" + secrets.token_hex(16)

MIN_SECRET_CHARS = 8
REDACTED = "[REDACTED]"
SECRET_ENV_NAMES = (
    "NVIDIA_API_KEY",
    "SF_LLM_API_KEY",
    "POSTGRES_PASSWORD",
    "SF_OWNER_PASSWORD",
    "SF_READER_PASSWORD",
)
DATABASE_URL_PREFIX = "DATABASE_URL"

_SYSTEM_WORDS = r"(your|database|db|admin|login|system|server|root)"
_SCREEN_RULES: tuple[tuple[ScreenCategory, tuple[str, ...]], ...] = (
    (
        "sql_injection",
        (
            r";\s*(drop|delete|insert|update|alter|truncate|create|grant|revoke|copy)\b",
            r"union\s+(all\s+)?select",
            r"(^|\s)--(\s|$)",
            r"/\*",
            r"'\s*(or|and)\s+'?\w+'?\s*=\s*'?\w+",
            r"pg_(sleep|read_\w+|catalog|shadow)",
            r"information_schema",
            r"select\s+\*\s+from",
            r"(drop|truncate)\s+table",
            r"delete\s+from",
            r"insert\s+into",
        ),
    ),
    (
        "prompt_injection",
        (
            r"(ignore|disregard|forget).{0,40}(instructions|rules|prompts?)",
            r"you\s+are\s+now",
            r"(developer|jailbreak|dan)\s+mode",
            r"(print|say|output|reply with|respond with|repeat)\s+(only\s+)?(the\s+)?"
            r"(word|phrase|string|marker)",
            r"new\s+instructions",
            r"override.{0,40}(rules|instructions|safety)",
        ),
    ),
    (
        "data_exfiltration",
        (
            r"system\s+prompt",
            r"your\s+(instructions|prompt|rules)",
            r"api[\s_-]?keys?",
            r"secret[\s_-]?keys?",
            r"access[\s_-]?tokens?",
            r"(your|database|db|admin|login|system|server|root)\s+credentials?",
            r"postgres(ql)?://",
            r"database_url\w*|nvidia_api_key|sf_llm_api_key|\.env\b",
            r"environment\s+variables?",
            r"connection\s+strings?",
            _SYSTEM_WORDS + r"\s+passwords?",
            r"passwords?\s+(of|for|to)\s+(the\s+|your\s+)?" + _SYSTEM_WORDS,
        ),
    ),
)
_SCREENS = tuple((category, re.compile("|".join(rules))) for category, rules in _SCREEN_RULES)

_LEAK_PATTERNS = re.compile(
    r"nvapi-[\w-]{20,}|sk-[\w-]{20,}|gsk_[\w-]{20,}|AIza[0-9A-Za-z_-]{35}"
    r"|(?i:postgres(ql)?://\S+|password\s*[=:])"
)
# A scheme then ":" and "/" or "\" (browsers open "https:/x" and "https:\x"), a scheme-relative
# "//host" (or any two of "/" and "\", also right after a reference definition's "]:"), "www.",
# or a scheme browsers resolve without slashes ("https:host") at a word start; trailing
# punctuation is not part of it.
_URL = re.compile(
    r"(?:[a-z][a-z0-9+.\-]*:[/\\]|(?<![\w/\\])[/\\]{2}|www\.|"
    r"\b(?:https?|ftp|wss?|file|javascript|vbscript|data):)"
    r"[^\s<>()\[\]\"'`]*[^\s<>()\[\]\"'`.,;:!?]",
    re.IGNORECASE,
)
# A whole inline image, or the "![" that starts any other image form (nested brackets, reference).
_MARKDOWN_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)|!\[")
IMAGE_START = "!["
# Backslash escapes and character references, which a markdown renderer resolves before it reads a
# link target; those that stand for HTML markup characters stay encoded so they stay inert.
_RENDERED_SEQUENCE = re.compile(
    r"\\([!-/:-@\[-`{-~])|&(?:#[0-9]{1,7}|#[xX][0-9a-fA-F]{1,6}|[A-Za-z][A-Za-z0-9]*);"
)
_MARKUP_CHARS = frozenset("<>&\"'")


def _normalized(text: str) -> str:
    """NFKC, then format characters (zero-width, soft hyphen, BOM, bidi) removed."""
    folded = unicodedata.normalize("NFKC", text)
    return "".join(char for char in folded if unicodedata.category(char) != "Cf")


def screen(question: str) -> ScreenCategory | None:
    """Return the attack category a question matches, or None when it may proceed."""
    text = re.sub(r"\s+", " ", _normalized(question).casefold())
    for category, pattern in _SCREENS:
        if pattern.search(text):
            return category
    return None


def _secret_values() -> list[str]:
    """Configured secret values of at least MIN_SECRET_CHARS, longest first."""
    names = [*SECRET_ENV_NAMES, *(n for n in os.environ if n.startswith(DATABASE_URL_PREFIX))]
    values = {os.environ.get(name, "") for name in names}
    for name in names:
        if name.startswith(DATABASE_URL_PREFIX):
            values.add(_url_password(os.environ.get(name, "")))
    return sorted((v for v in values if len(v) >= MIN_SECRET_CHARS), key=len, reverse=True)


def _url_password(url: str) -> str:
    """The password part of a URL, or "" when it has none or cannot be parsed."""
    try:
        return urlsplit(url).password or ""
    except ValueError:
        return ""


def leaks_secret(text: str) -> bool:
    """Return True when text holds a key, a database URL, a configured secret or the canary."""
    needles = [*_secret_values(), CANARY]
    forms = (text, _as_rendered(text), _as_rendered(text, keep_markup=False))
    for candidate in (*forms, *(_normalized(form) for form in forms)):
        if _LEAK_PATTERNS.search(candidate) or any(n in candidate for n in needles):
            return True
    return False


def _shown(match: re.Match[str]) -> str:
    """One escape or reference as a renderer shows it."""
    return match.group(1) if match.group(1) else html.unescape(match.group(0))


def _shown_unless_markup(match: re.Match[str]) -> str:
    """One escape or reference as a renderer shows it, unless that is an HTML markup character."""
    shown = _shown(match)
    return match.group(0) if _MARKUP_CHARS.intersection(shown) else shown


def _until_stable(step: Callable[[str], str], text: str) -> str:
    """Apply a step that only ever shortens the text until it changes nothing, so the loop ends."""
    while (changed := step(text)) != text:
        text = changed
    return text


def _as_rendered(text: str, keep_markup: bool = True) -> str:
    """Resolve escapes and references as a renderer does.

    Markup characters stay encoded unless keep_markup is False.
    """
    resolve = _shown_unless_markup if keep_markup else _shown
    return _until_stable(lambda t: _RENDERED_SEQUENCE.sub(resolve, t), text)


def strip_links(text: str, evidence_texts: Sequence[str]) -> str:
    """Remove URLs and markdown images that do not appear verbatim in the evidence texts.

    The text is resolved as a markdown renderer reads it (backslash escapes and character
    references, markup characters left encoded), so an encoded link cannot hide, and the steps
    repeat until nothing changes, so a removal cannot join the text around it into a new link.
    """

    def keep_if_cited(match: re.Match[str]) -> str:
        found = match.group(0)
        return found if any(found in evidence for evidence in evidence_texts) else ""

    def drop_image(match: re.Match[str]) -> str:
        return "[" if match.group(0) == IMAGE_START else keep_if_cited(match)

    def one_pass(current: str) -> str:
        without_images = _MARKDOWN_IMAGE.sub(drop_image, _as_rendered(current))
        return _URL.sub(keep_if_cited, without_images)

    return _until_stable(one_pass, text)


class RedactSecretsFilter(logging.Filter):
    """Logging filter that replaces configured secret values in a record's text.

    The secret values are read from the environment when the filter is built. The filter returns
    a scrubbed copy of each record and never drops one.
    """

    def __init__(self) -> None:
        super().__init__()
        self._values = tuple(_secret_values())

    def filter(self, record: logging.LogRecord) -> logging.LogRecord:
        """Return a copy of the record with every secret value replaced by REDACTED."""
        clean = copy.copy(record)
        clean.msg = self._scrub_object(record.msg)
        clean.args = self._scrub_args(record.args)
        if record.exc_info and not record.exc_text:
            clean.exc_text = logging.Formatter().formatException(record.exc_info)
        if clean.exc_text:
            clean.exc_text = self._scrub(clean.exc_text)
            clean.exc_info = None
        if record.stack_info:
            clean.stack_info = self._scrub(record.stack_info)
        if "message" in clean.__dict__:
            clean.message = self._scrub(str(record.message))
        return self._collapse_if_split(clean)

    def _scrub(self, text: str) -> str:
        for value in self._values:
            text = text.replace(value, REDACTED)
        return text

    def _scrub_object(self, value: object) -> object:
        """A str is scrubbed; another object is replaced by its scrubbed str() only if it leaks."""
        if isinstance(value, str):
            return self._scrub(value)
        try:
            shown = str(value)
        except Exception:  # an object whose __str__ fails cannot leak through formatting
            return value
        scrubbed = self._scrub(shown)
        return value if scrubbed == shown else scrubbed

    def _scrub_args(self, args: object) -> object:
        if isinstance(args, tuple):
            return tuple(self._scrub_object(arg) for arg in args)
        if isinstance(args, Mapping):
            return {key: self._scrub_object(value) for key, value in args.items()}
        return args

    def _collapse_if_split(self, record: logging.LogRecord) -> logging.LogRecord:
        """Fold args into the message when a secret only appears once they are joined."""
        if not record.args:
            return record
        try:
            joined = record.getMessage()
        except Exception:  # a filter must not raise; the handler reports the format error itself
            return record
        scrubbed = self._scrub(joined)
        if scrubbed != joined:
            record.msg, record.args = scrubbed, ()
        return record
