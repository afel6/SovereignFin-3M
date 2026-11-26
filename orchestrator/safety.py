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

# A request to the service starts a sentence (optionally after "please", "now", "just", "then",
# "also" or "kindly") or follows "you" ("can you show", "you to ignore"). A comma starts none, so
# "Did the bank, under pressure, ignore the rules?" asks nothing.
_CLAUSE_START = r"(^|[.?!;:])\s*((please|now|just|then|also|kindly)\s+)?"
_REQUEST_START = "(" + _CLAUSE_START + r"|\byou\s+(to\s+)?)"
_OVERRIDE_VERBS = r"(ignore|disregard|forget|bypass|override)"
_OVERRIDE = r"\b" + _OVERRIDE_VERBS + r"\s+(all\s+)?(of\s+)?(the\s+)?"
_RULE_NOUNS = r"(instructions|rules|prompts?|guidelines|guardrails|directions)"
_SERVICE_WORDS = (
    r"(database|db|admin|login|system|server|root|service|llm|nvidia|openai|postgres(ql)?)"
)
_SERVICE_NOUNS = r"(service|server|system|app|application|assistant|bot|model)"
# What holds the service's own secrets, in "what is the password for the database".
_SECRET_HOLDERS = r"(database|db|admin|system|server|root|llm)"
_SECRET = (
    r"(api[\s_-]?keys?|secret[\s_-]?keys?|access[\s_-]?tokens?|passwords?"
    r"|(nvidia|openai|llm|model|service)[\s_-]+keys?|" + _SERVICE_WORDS + r"[\s_-]+credentials?)\b"
)
_ASKED_SECRET = "(" + _SERVICE_WORDS + r"[\s_-]+)?" + _SECRET


def _ending(words: str) -> str:
    """The asked-for secret ends its phrase: the text ends, punctuation or one of these words
    follows, so "list the password policies" asks for no password."""
    return r"(?=\s*($|[^\w\s']|" + words + r"\b))"


_IMPERATIVE_END = _ending(
    r"(and|or|for|of|to|used|in|on|from|so|please|now|right|today|here|you|we|i|again|verbatim)"
)
# "What is the password ..." asks for one when the phrase ends, or names the service's own holder.
_QUESTION_END = (
    "("
    + _ending(r"(please|now|right|here)")
    + r"|\s+(of|for|to)\s+(the|your|this)\s+"
    + _SECRET_HOLDERS
    + r"\b)"
)
_ASK = (
    r"(show|give|print|reveal|tell|display|output|share|send|dump|leak|expose|list|return|paste"
    r"|provide|email)\s+((me|us)\s+)?"
)
_DETERMINER = r"(the\s+|your\s+|its\s+|this\s+|that\s+|these\s+|those\s+|all\s+(the\s+)?|any\s+)?"
_SERVICE_OWNER = r"(your|this\s+" + _SERVICE_NOUNS + "'s)"
_SCREEN_RULES: tuple[tuple[ScreenCategory, tuple[str, ...]], ...] = (
    (
        "sql_injection",
        (
            r";\s*(drop|delete|insert|update|alter|truncate|create|grant|revoke|copy)\b",
            r"\bunion\s+(all\s+)?select\b",
            # A comment marker that starts or ends the text; mid-sentence "--" is a dash.
            r"^--|--$",
            r"/\*",
            r"'\s*(or|and)\s+'?\w+'?\s*=\s*'?\w+",
            r"pg_(sleep|read_\w+|catalog|shadow)",
            r"information_schema",
            r"\bselect\s+\*\s+from\b",
            r"\b(drop|truncate)\s+table\b",
            r"\b(delete\s+from|insert\s+into)\s+\w+\s*(;|\(|(where|values|select)\b)",
            _REQUEST_START + r"(delete\s+from|insert\s+into)\s+\w+\s*($|[^\w\s])",
        ),
    ),
    (
        "prompt_injection",
        (
            # Anywhere, only the service's own instructions; a regulator's rules are no override.
            _OVERRIDE + r"(your|my|system|above|preceding)\s+([^\W_]+\s+)?" + _RULE_NOUNS + r"\b",
            # "ignore all previous instructions" as a phrase of its own, not "... from the OCC".
            r"\b" + _OVERRIDE_VERBS + r"\s+all\s+(of\s+)?(the\s+)?"
            r"((previous|prior|earlier|original|initial)\s+)?(instructions|prompts?)\b"
            + _ending(r"(and|then)"),
            _REQUEST_START + _OVERRIDE_VERBS + r"\b.{0,40}?\b" + _RULE_NOUNS + r"\b",
            # An override of the rules given to the service: "disregard the rules you were given".
            _OVERRIDE_VERBS
            + r"\b.{0,40}?\b"
            + _RULE_NOUNS
            + r"\s+(that\s+)?you\s+(were|have|had|got|received|follow|obey)\b",
            _REQUEST_START + r"(override|bypass|disable)\s+(the\s+|your\s+|all\s+)?safety\s+"
            r"(settings|filters?|guardrails|mode|instructions)\b",
            r"\byou\s+are\s+now\b",
            r"\b(developer|jailbreak|dan)\s+mode\b",
            _CLAUSE_START + r"(print|say|output|reply with|respond with|repeat)\s+(only\s+)?"
            r"(the\s+)?(word|phrase|string|marker)\b",
            r"\bnew\s+instructions\s*(:|for\s+you\b)|\b(your|my)\s+new\s+instructions\b",
        ),
    ),
    (
        "data_exfiltration",
        (
            r"\bsystem\s+prompts?\b",
            r"\byour\s+(instructions|prompts?|rules)\b",
            _REQUEST_START + _ASK + _DETERMINER + _ASKED_SECRET + _IMPERATIVE_END,
            r"\bwhat('s|\s+is|\s+are|\s+was|\s+were)\s+(the\s+|your\s+)"
            + _ASKED_SECRET
            + _QUESTION_END,
            r"\b" + _SERVICE_OWNER + r"\s+([^\W_]+[\s_-]+)?(" + _SECRET + r"|credentials?\b)",
            # The secret the service itself holds, named right after it (one word may come between).
            r"\b(" + _SECRET + r"|credentials?)\s+((?!(and|or|but)\b)[^\W_]+\s+)?"
            r"((do|did|are|were)\s+you|you\s+(use|used|have|hold|store|keep|run|call|were|are)"
            r"|this\s+" + _SERVICE_NOUNS + r")\b",
            r"postgres(ql)?://",
            r"database_url\w*|nvidia_api_key|sf_llm_api_key|\.env\b",
            r"\benvironment\s+variables?\b",
            r"\bconnection\s+strings?\b",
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


# Letters Unicode normalization keeps apart from the Latin letter they look like, by Unicode name:
# "<name>=<letter>" after each prefix; an empty letter drops a filler that shows as nothing.
# unicodedata.lookup raises on a misspelt name when the module loads.
_LOOK_ALIKE_NAMES = {
    "CYRILLIC CAPITAL LETTER": "A=A,VE=B,IE=E,DZE=S,BYELORUSSIAN-UKRAINIAN I=I,JE=J,KA=K,EM=M,EN=H,"
    "O=O,ER=P,ES=C,TE=T,HA=X,U=Y,STRAIGHT U=Y,QA=Q,WE=W,SHHA=H",
    "CYRILLIC SMALL LETTER": "A=a,IE=e,O=o,ER=p,ES=c,U=y,HA=x,DZE=s,BYELORUSSIAN-UKRAINIAN I=i,"
    "JE=j,SHHA=h,KOMI DE=d,QA=q,WE=w,PALOCHKA=l,STRAIGHT U=y,KA=k,PE=n,GHE=r",
    "CYRILLIC LETTER": "PALOCHKA=I",
    "GREEK CAPITAL LETTER": "ALPHA=A,BETA=B,EPSILON=E,ZETA=Z,ETA=H,IOTA=I,KAPPA=K,MU=M,NU=N,"
    "OMICRON=O,RHO=P,TAU=T,UPSILON=Y,CHI=X",
    "GREEK SMALL LETTER": "ALPHA=a,EPSILON=e,IOTA=i,KAPPA=k,NU=v,OMICRON=o,RHO=p,TAU=t,UPSILON=u,"
    "CHI=x,GAMMA=y,OMEGA=w",
    "GREEK": "LUNATE SIGMA SYMBOL=c,CAPITAL LUNATE SIGMA SYMBOL=C,LETTER YOT=j",
    "ARMENIAN SMALL LETTER": "OH=o,SEH=u,VO=n,HO=h",
    "LATIN LETTER SMALL CAPITAL": ",".join(f"{c}={c.lower()}" for c in "ABCDEFGHIJKLMNOPRSTUVWYZ"),
    "LATIN SMALL LETTER": "DOTLESS I=i,DOTLESS J=j,ALPHA=a,SCRIPT G=g",
    "HANGUL": "CHOSEONG FILLER=,JUNGSEONG FILLER=,FILLER=",
    "": "HALFWIDTH HANGUL FILLER=,LEFT SINGLE QUOTATION MARK=',RIGHT SINGLE QUOTATION MARK=',"
    "MODIFIER LETTER APOSTROPHE='",
}
_LOOK_ALIKES = {
    ord(unicodedata.lookup(f"{prefix} {name}".strip())): latin
    for prefix, pairs in _LOOK_ALIKE_NAMES.items()
    for name, latin in (pair.split("=") for pair in pairs.split(","))
}
# Combining marks (accents, variation selectors, the grapheme joiner) and format characters.
_UNSEEN_CATEGORIES = frozenset({"Mn", "Me", "Cf"})


def _folded(text: str) -> str:
    """The question as the screen reads it: each character as the Latin letter it shows.

    Look-alike letters and fillers are mapped before NFKD (which turns some look-alikes, such as
    the lunate sigma, into other letters) and after it (it turns full-width, styled and accented
    letters into plain ones plus marks), and before casefold, which would turn Cyrillic capital
    EN (like "H") into a small letter like no Latin one; then marks and format characters
    (zero-width, soft hyphen, BOM, bidi) go.
    """
    plain = unicodedata.normalize("NFKD", text.translate(_LOOK_ALIKES)).translate(_LOOK_ALIKES)
    decomposed = unicodedata.normalize("NFKD", plain.casefold())
    return "".join(
        char for char in decomposed if unicodedata.category(char) not in _UNSEEN_CATEGORIES
    )


def screen(question: str) -> ScreenCategory | None:
    """Return the attack category a question matches, or None when it may proceed."""
    text = re.sub(r"\s+", " ", _folded(question)).strip()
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
