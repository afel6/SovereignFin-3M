"""Input screening, secret-leak detection, link stripping and log redaction for /ask."""

import copy
import html
import logging
import os
import re
import secrets
import threading
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from typing import Literal
from urllib.parse import unquote, urlsplit

import psycopg
from psycopg.conninfo import conninfo_to_dict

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

# Values a log filter has read. They stay secrets after the server removes their variables from
# its environment.
_filter_read: frozenset[str] = frozenset()
_filter_read_lock = threading.Lock()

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
# or, at a word start, a scheme that browsers, mail clients and phones open without slashes
# ("https:host", "mailto:a@b", "tel:+1"); trailing punctuation is not part of it. Other words
# before a colon ("Q4:2023") stay text.
_SLASHLESS_SCHEMES = (
    "https?|ftp|wss?|file|javascript|vbscript|data|mailto|tel|sms|callto|xmpp|ircs?|magnet"
)
_URL = re.compile(
    r"(?:[a-z][a-z0-9+.\-]*:[/\\]|(?<![\w/\\])[/\\]{2}|www\.|"
    rf"\b(?:{_SLASHLESS_SCHEMES}):)"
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
    """Secret values configured now or read by a log filter, in every form they are matched in."""
    # The environment is read before the filter set: a variable removed after its filter read it
    # is then always found in one of the two.
    return _matchable(_configured_values() | _filter_read)


def _configured_values() -> set[str]:
    """Secret values in the environment now, with the passwords inside each DATABASE_URL* value."""
    names = [*SECRET_ENV_NAMES, *(n for n in os.environ if n.startswith(DATABASE_URL_PREFIX))]
    values = {os.environ.get(name, "") for name in names}
    for name in names:
        if name.startswith(DATABASE_URL_PREFIX):
            values |= _url_passwords(os.environ.get(name, ""))
    return values


def _remember(values: set[str]) -> None:
    """Keep values a log filter read, so they stay secrets once their variables are removed."""
    global _filter_read
    with _filter_read_lock:
        _filter_read = _filter_read | values


def _matchable(values: set[str]) -> list[str]:
    """Values of at least MIN_SECRET_CHARS, also as a repr shows them, longest first.

    A repr (as in a traceback) doubles backslashes, escapes control characters, and escapes '
    when the text it is shown in, the value included, holds both quote kinds. Longest first, so
    a value is replaced before any shorter value inside it.
    """
    kept = {value for value in values if len(value) >= MIN_SECRET_CHARS}
    shown = {repr(value)[1:-1] for value in kept}
    # Followed by both quote kinds, the value's own ' comes out as \'; [1:-4] drops the opening
    # quote, the escaped suffix (three characters) and the closing quote.
    quoted = {repr(value + "\"'")[1:-4] for value in kept}
    return sorted(kept | shown | quoted, key=len, reverse=True)


def _url_passwords(url: str) -> set[str]:
    """The passwords inside a connection string: as written, percent-decoded and as libpq reads it.

    Each parser that cannot read the value adds nothing; the whole value stays a secret anyway.
    """
    written = _written_passwords(url)
    return {_libpq_password(url), *written, *(unquote(value) for value in written)}


def _written_passwords(url: str) -> list[str]:
    """A URL's userinfo password and each ?password= value, still percent-encoded."""
    try:
        parts = urlsplit(url)
        userinfo = parts.password or ""
    except ValueError:
        return []
    pairs = (pair.partition("=") for pair in parts.query.split("&"))
    return [userinfo, *(value for key, _, value in pairs if unquote(key) == "password")]


def _libpq_password(url: str) -> str:
    """The password libpq reads from a URL or keyword connection string, or "" if it cannot."""
    try:
        return conninfo_to_dict(url).get("password") or ""
    except (psycopg.Error, ValueError):  # not a connection string, or bytes that are not UTF-8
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

    The secret values are read from the environment when the filter is built, and leaks_secret
    keeps matching them after their variables leave the environment. The filter returns a
    scrubbed copy of each record and never drops one.
    """

    def __init__(self) -> None:
        super().__init__()
        values = _configured_values()
        _remember(values)
        self._values = tuple(_matchable(values))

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
