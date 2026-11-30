"""Tests for the logging filter that replaces configured secret values."""

import io
import logging
import os
import uuid
from collections.abc import Callable

import pytest
from uvicorn.logging import AccessFormatter

from orchestrator import safety
from orchestrator.safety import RedactSecretsFilter

SECRET_ENV_NAMES = (
    "NVIDIA_API_KEY",
    "SF_LLM_API_KEY",
    "POSTGRES_PASSWORD",
    "SF_OWNER_PASSWORD",
    "SF_READER_PASSWORD",
)
REDACTED = "[REDACTED]"
SECRET = "tok-Zq81xPlain-93"
STACK_SECRET = "stack-secret-value"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove every secret variable so the machine's environment never decides a result, and
    forget the values each test's filters read once the test ends."""
    for name in SECRET_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    for name in [n for n in os.environ if n.startswith("DATABASE_URL")]:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(safety, "_filter_read", frozenset())


Capture = Callable[..., tuple[logging.Logger, io.StringIO]]


@pytest.fixture
def capture() -> Capture:
    """Build loggers that write through a handler carrying the filter, and clean up."""
    made: list[tuple[logging.Logger, logging.Handler]] = []

    def make(
        flt: logging.Filter | None,
        formatter: logging.Formatter | None = None,
    ) -> tuple[logging.Logger, io.StringIO]:
        logger = logging.getLogger(f"safety-test-{uuid.uuid4().hex}")
        logger.setLevel(logging.DEBUG)
        logger.propagate = False
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        handler.setFormatter(formatter or logging.Formatter("%(message)s"))
        if flt is not None:
            handler.addFilter(flt)
        logger.addHandler(handler)
        made.append((logger, handler))
        return logger, stream

    yield make
    for logger, handler in made:
        logger.removeHandler(handler)
        handler.close()


@pytest.fixture
def secret_filter(monkeypatch: pytest.MonkeyPatch) -> RedactSecretsFilter:
    monkeypatch.setenv("SF_LLM_API_KEY", SECRET)
    return RedactSecretsFilter()


@pytest.mark.parametrize(
    ("message", "args", "expected"),
    [
        (f"key is {SECRET} ok", (), f"key is {REDACTED} ok"),
        (
            "%s %d %s %s",
            ("plain", 7, SECRET, ValueError(f"bad {SECRET}")),
            f"plain 7 {REDACTED} bad {REDACTED}",
        ),
        ("%(k)s and %(n)d", ({"k": SECRET, "n": 3},), f"{REDACTED} and 3"),
    ],
)
def test_filter_scrubs_message_and_args(
    capture: Capture, secret_filter: RedactSecretsFilter, message: str, args: tuple, expected: str
) -> None:
    logger, stream = capture(secret_filter)
    logger.info(message, *args)
    assert stream.getvalue().strip() == expected


def test_filter_scrubs_traceback_but_keeps_it(
    capture: Capture, secret_filter: RedactSecretsFilter
) -> None:
    logger, stream = capture(secret_filter)
    try:
        raise RuntimeError(f"boom {SECRET}")
    except RuntimeError:
        logger.exception("failed")
    out = stream.getvalue()
    assert "Traceback" in out
    assert f"RuntimeError: boom {REDACTED}" in out
    assert SECRET not in out


def test_filter_scrubs_stack_info(capture: Capture, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SF_LLM_API_KEY", STACK_SECRET)
    plain_logger, plain_stream = capture(None)
    plain_logger.info("hi", stack_info=True)  # stack-secret-value
    logger, stream = capture(RedactSecretsFilter())
    logger.info("hi", stack_info=True)  # stack-secret-value
    assert STACK_SECRET in plain_stream.getvalue()
    out = stream.getvalue()
    assert "Stack (most recent call last)" in out
    assert STACK_SECRET not in out


def test_filter_keeps_access_log_arguments_formattable(
    capture: Capture, secret_filter: RedactSecretsFilter
) -> None:
    fmt = AccessFormatter('%(client_addr)s "%(request_line)s" %(status_code)s', use_colors=False)
    logger, stream = capture(secret_filter, fmt)
    args = ("127.0.0.1:5000", "GET", f"/ask?k={SECRET}", "1.1", 200)
    logger.info('%s - "%s %s HTTP/%s" %d', *args)
    out = stream.getvalue().strip()
    assert out.startswith("127.0.0.1:5000")
    assert f"GET /ask?k={REDACTED} HTTP/1.1" in out
    assert "200" in out


def test_filter_returns_new_record_and_leaves_original_unchanged(
    secret_filter: RedactSecretsFilter,
) -> None:
    args = ("127.0.0.1:5000", "GET", f"/ask?k={SECRET}", "1.1", 200)
    record = logging.LogRecord("n", logging.INFO, __file__, 1, f"m {SECRET} %s", ("a",), None)
    access = logging.LogRecord("n", logging.INFO, __file__, 1, "%s %s %s %s %d", args, None)
    out = secret_filter.filter(record)
    out_access = secret_filter.filter(access)
    assert isinstance(out, logging.LogRecord)
    assert out is not record
    assert record.msg == f"m {SECRET} %s"
    assert record.args == ("a",)
    assert out.msg == f"m {REDACTED} %s"
    assert isinstance(out_access, logging.LogRecord)
    assert access.args == args
    assert len(out_access.args) == 5
    assert out_access.args[0] == "127.0.0.1:5000"
    assert out_access.args[4] == 200
    assert out_access.args[2] == f"/ask?k={REDACTED}"


def test_filter_reads_environment_only_when_built(
    capture: Capture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SF_LLM_API_KEY", SECRET)
    flt = RedactSecretsFilter()
    monkeypatch.delenv("SF_LLM_API_KEY")
    monkeypatch.setenv("NVIDIA_API_KEY", "later-value-1234")
    logger, stream = capture(flt)
    logger.info(f"{SECRET} {'later-value-1234'}")
    assert stream.getvalue().strip() == f"{REDACTED} later-value-1234"


def test_filter_keeps_every_record(capture: Capture) -> None:
    logger, stream = capture(RedactSecretsFilter())
    logger.info("nothing secret")
    logger.warning("again")
    assert stream.getvalue().splitlines() == ["nothing secret", "again"]


def test_filter_ignores_values_shorter_than_eight(
    capture: Capture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SF_LLM_API_KEY", "abcd123")
    logger, stream = capture(RedactSecretsFilter())
    logger.info("value abcd123")
    assert stream.getvalue().strip() == "value abcd123"


def test_filter_replaces_longest_value_first(
    capture: Capture, monkeypatch: pytest.MonkeyPatch
) -> None:
    password = "Rdr-pass-77"
    url = f"postgresql://sf_reader:{password}@localhost:5432/sf"
    monkeypatch.setenv("SF_READER_PASSWORD", password)
    monkeypatch.setenv("DATABASE_URL", url)
    logger, stream = capture(RedactSecretsFilter())
    logger.info("connect %s", url)
    logger.info("pw %s", password)
    assert stream.getvalue().splitlines() == [f"connect {REDACTED}", f"pw {REDACTED}"]


def test_filter_scrubs_password_part_of_database_url(
    capture: Capture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL_OWNER", "postgresql://own:Own-pass-55@localhost/sf")
    logger, stream = capture(RedactSecretsFilter())
    logger.info("pw Own-pass-55")
    assert stream.getvalue().strip() == f"pw {REDACTED}"


def test_filter_folds_args_when_a_secret_spans_them(
    capture: Capture, secret_filter: RedactSecretsFilter
) -> None:
    logger, stream = capture(secret_filter)
    logger.info("%s%s", SECRET[:5], SECRET[5:])
    assert stream.getvalue().strip() == REDACTED


class _Unprintable:
    def __str__(self) -> str:
        raise RuntimeError("no text")


@pytest.mark.parametrize(("message", "args"), [("%d items", ("many",)), ("%s", (_Unprintable(),))])
def test_filter_never_raises_on_a_broken_record(
    capture: Capture,
    secret_filter: RedactSecretsFilter,
    monkeypatch: pytest.MonkeyPatch,
    message: str,
    args: tuple,
) -> None:
    logger, _ = capture(secret_filter)
    monkeypatch.setattr(logging, "raiseExceptions", False)
    logger.info(message, *args)


# (secret, the text a KeyError carries with it): a backslash doubles in a repr, and a ' is
# escaped when the text, the secret included, holds both quote kinds.
REPR_CASES = [("Q7" + chr(92) + "dk9@zz-pw", "{}"), ("p@ss w0rd'XYZ", 'no "{}"')]


@pytest.mark.parametrize(("password", "template"), REPR_CASES)
def test_filter_scrubs_a_secret_shown_in_repr_form_in_a_traceback(
    capture: Capture, monkeypatch: pytest.MonkeyPatch, password: str, template: str
) -> None:
    monkeypatch.setenv("SF_READER_PASSWORD", password)
    logger, stream = capture(RedactSecretsFilter())
    try:
        raise KeyError(template.format(password))
    except KeyError:
        logger.exception("lookup failed")
    out = stream.getvalue()
    assert repr(template.format(password)) not in out
    assert "KeyError: " + repr(template.format(REDACTED)) in out


def test_filter_ignores_repr_form_of_a_value_shorter_than_eight(
    capture: Capture, monkeypatch: pytest.MonkeyPatch
) -> None:
    short = "abc" + chr(92) + "def"
    monkeypatch.setenv("SF_LLM_API_KEY", short)
    logger, stream = capture(RedactSecretsFilter())
    logger.info("value %s", repr(short)[1:-1])
    assert stream.getvalue().strip() == "value " + repr(short)[1:-1]
