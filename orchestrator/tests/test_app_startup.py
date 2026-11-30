"""App startup: loopback checks, log redaction, checkpoint file, warm-up, the launcher."""

import io
import logging
import os
import re
import socket
import sqlite3
import stat
import subprocess
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver

import orchestrator.app
import orchestrator.graph
import orchestrator.startup
from orchestrator import __main__ as entry
from orchestrator.app import StartupError, create_app
from orchestrator.llm import StubLLM
from orchestrator.safety import RedactSecretsFilter
from orchestrator.tests.backend_fakes import SERVER_ENV_VARS, clear_env
from orchestrator.tests.conftest import FakeEngines, plan_json
from rag_engine.store import RetrievalError

REPO_ROOT = Path(__file__).resolve().parents[2]
SUBPROCESS_LIMIT_S = 120
PASSWORD = "pw" + "-" + "s3cret"
LOOPBACK_URL = f"postgresql://u:{PASSWORD}@127.0.0.1:5432/x"
FOREIGN_URL = f"postgresql://u:{PASSWORD}@db.example:5432/x"
LOGGER_NAMES = ("", "uvicorn", "uvicorn.error", "uvicorn.access")
DATABASE_MESSAGE = "DATABASE_URL must point to 127.0.0.1"
REAL_BUILD_GRAPHS = orchestrator.graph.build_graphs
HIDDEN_NAMES = (
    "DATABASE_URL_OWNER",
    "DATABASE_URL_ADMIN",
    "POSTGRES_PASSWORD",
    "SF_OWNER_PASSWORD",
)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_env(monkeypatch, SERVER_ENV_VARS)
    monkeypatch.setenv("SF_LLM_PROVIDER", "stub")


@pytest.fixture(autouse=True)
def built(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Record the saver given to build_graphs instead of compiling the real graphs."""
    savers: list[Any] = []
    monkeypatch.setattr(orchestrator.graph, "build_graphs", lambda saver: savers.append(saver))
    return savers


@pytest.fixture(autouse=True)
def checkpoint_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    path = tmp_path / "data" / "c.sqlite"
    monkeypatch.setattr(orchestrator.app, "CHECKPOINT_PATH", path)
    monkeypatch.setattr(orchestrator.startup, "CHECKPOINT_PATH", path)
    return path


def start(saver: Any = None, warm_up: bool = False) -> None:
    """Run the lifespan once; startup errors raise out."""
    app = create_app(checkpointer=InMemorySaver() if saver is None else saver, warm_up=warm_up)
    with TestClient(app, base_url="http://127.0.0.1"):
        pass


@pytest.mark.parametrize(
    "url",
    [
        FOREIGN_URL,
        f"postgresql://u:{PASSWORD}@127.0.0.1:5432/x?host=evil.example",
        f"postgresql://u:{PASSWORD}@127.0.0.1:5432/x?hostaddr=10.0.0.1",
        f"postgresql://u:{PASSWORD}@127.0.0.1,evil.example/x",
        f"postgresql://u:{PASSWORD}@127.0.0.1:5432/x?service=x",
        "postgresql:///x",
        f"postgresql://u:{PASSWORD}@127.0.0.1/x?bogus=1",
    ],
    ids=[
        "foreign",
        "host-param",
        "hostaddr-param",
        "host-list",
        "service",
        "no-host",
        "unparsable",
    ],
)
def test_non_loopback_database_url_stops_startup(
    url: str, monkeypatch: pytest.MonkeyPatch, built: list[Any]
) -> None:
    """Fails an app that checks only the URL authority, or that echoes the password or host."""
    monkeypatch.setenv("DATABASE_URL", url)
    with pytest.raises(StartupError) as caught:
        start()
    assert str(caught.value) == DATABASE_MESSAGE
    for secret in (PASSWORD, "evil.example", "db.example", "10.0.0.1"):
        assert secret not in str(caught.value)
    assert built == []


@pytest.mark.parametrize("name", ["PGHOSTADDR", "PGSERVICE"])
def test_libpq_override_variables_stop_startup(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Fails an app that ignores variables libpq applies even when the URL has a host."""
    monkeypatch.setenv("DATABASE_URL", LOOPBACK_URL)
    monkeypatch.setenv(name, "x")
    with pytest.raises(StartupError, match=f"^{name} must point to 127.0.0.1$"):
        start()


def test_foreign_qdrant_url_stops_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fails an app that does not check QDRANT_URL."""
    monkeypatch.setenv("QDRANT_URL", "http://qdrant.example:6333")
    with pytest.raises(StartupError) as caught:
        start()
    assert str(caught.value) == "QDRANT_URL must point to 127.0.0.1"


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "[::1]", "127.0.0.1,localhost"])
def test_loopback_database_hosts_start(
    host: str, monkeypatch: pytest.MonkeyPatch, built: list[Any]
) -> None:
    """Fails an app that rejects a loopback spelling or a loopback-only host list."""
    monkeypatch.setenv("DATABASE_URL", f"postgresql://u:{PASSWORD}@{host}/x")
    start()
    assert len(built) == 1


@pytest.mark.parametrize("qdrant", [None, "", "http://localhost:6333"])
def test_loopback_or_unset_qdrant_starts(
    qdrant: str | None, monkeypatch: pytest.MonkeyPatch, built: list[Any]
) -> None:
    """Fails an app that treats an unset or empty QDRANT_URL as foreign."""
    if qdrant is not None:
        monkeypatch.setenv("QDRANT_URL", qdrant)
    start()
    assert len(built) == 1


def test_unset_database_url_with_service_variable_starts(
    monkeypatch: pytest.MonkeyPatch, built: list[Any]
) -> None:
    """Fails an app that checks libpq variables when there is no DATABASE_URL."""
    monkeypatch.setenv("PGSERVICE", "x")
    start()
    assert len(built) == 1


def _handlers() -> list[tuple[str, logging.Handler]]:
    return [(n, h) for n in LOGGER_NAMES for h in logging.getLogger(n).handlers]


def _redacting(handler: logging.Handler) -> bool:
    return any(isinstance(f, RedactSecretsFilter) for f in handler.filters)


@pytest.fixture
def saved_logging() -> Iterator[None]:
    """uvicorn.Config changes process-wide logging; put every logger back afterwards."""
    state = []
    for name in LOGGER_NAMES:
        log = logging.getLogger(name)
        state.append((log, list(log.handlers), log.level, log.propagate, list(log.filters)))
    filters = {h: list(h.filters) for _, h in _handlers()}
    yield
    for log, handlers, level, propagate, log_filters in state:
        log.handlers[:] = handlers
        log.setLevel(level)
        log.propagate = propagate
        log.filters[:] = log_filters
    for handler, kept in filters.items():
        handler.filters[:] = kept


def test_every_log_handler_redacts_secrets_during_the_lifespan(
    monkeypatch: pytest.MonkeyPatch, saved_logging: None
) -> None:
    """Fails an app that skips a handler (or adds the filter to loggers) so a key reaches a log."""
    key = "nvapi" + "-" + "x" * 40
    monkeypatch.setenv("NVIDIA_API_KEY", key)
    app = create_app(checkpointer=InMemorySaver(), warm_up=False)
    uvicorn.Config(app)
    stream = io.StringIO()
    logging.getLogger("uvicorn").handlers[0].setStream(stream)
    with TestClient(app, base_url="http://127.0.0.1"):
        assert _handlers()
        assert all(_redacting(h) for _, h in _handlers())
        logging.getLogger("uvicorn.error").error("trouble with %s end", key)
        text = stream.getvalue()
    assert "trouble with" in text
    assert key not in text
    assert not any(_redacting(h) for _, h in _handlers())


def test_root_without_a_handler_gets_a_filtered_one_that_is_removed_after(
    monkeypatch: pytest.MonkeyPatch, saved_logging: None
) -> None:
    """Fails an app that leaves root unfiltered (lastResort) or keeps its own handler."""
    root = logging.getLogger()
    root.handlers[:] = []
    with TestClient(create_app(checkpointer=InMemorySaver(), warm_up=False)):
        assert len(root.handlers) == 1
        assert _redacting(root.handlers[0])
    assert root.handlers == []


def test_checkpoint_file_is_created_and_given_to_the_graphs(
    checkpoint_path: Path, built: list[Any]
) -> None:
    """Fails an app that builds the graphs on another saver or leaves the connection open."""
    with TestClient(create_app(warm_up=False)):
        assert checkpoint_path.is_file()
        assert isinstance(built[0], SqliteSaver)
    with pytest.raises(sqlite3.ProgrammingError):
        built[0].conn.execute("select 1")


def test_a_passed_saver_is_used_as_is(built: list[Any]) -> None:
    """Fails an app that wraps or replaces the saver it is given."""
    saver = InMemorySaver()
    start(saver)
    assert built[0] is saver


def test_checkpoint_folder_that_cannot_be_made_stops_startup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Fails an app that lets the raw OSError out or names the wrong problem."""
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setattr(orchestrator.app, "CHECKPOINT_PATH", blocker / "sub" / "c.sqlite")
    with pytest.raises(StartupError, match=r"^The checkpoint folder data/checkpoints cannot be"):
        with TestClient(create_app(warm_up=False)):
            pass


@pytest.fixture
def read_only_checkpoint(checkpoint_path: Path) -> Iterator[Path]:
    checkpoint_path.parent.mkdir(parents=True)
    checkpoint_path.write_bytes(b"")
    checkpoint_path.chmod(stat.S_IREAD)
    try:
        yield checkpoint_path
    finally:
        checkpoint_path.chmod(stat.S_IREAD | stat.S_IWRITE)


def test_read_only_checkpoint_file_stops_startup(read_only_checkpoint: Path) -> None:
    """Fails an app that only connects and never proves the file can be written."""
    pattern = r"^The checkpoint database data/checkpoints/orchestrator\.sqlite cannot be opened"
    with pytest.raises(StartupError, match=pattern):
        with TestClient(create_app(warm_up=False)):
            pass


def test_warm_up_searches_once(fake_engines: FakeEngines) -> None:
    """Fails an app that never warms up or asks for more than one passage."""
    start(warm_up=True)
    assert fake_engines.calls == [("search", ("warm up",), {"k": 1})]


def test_warm_up_failure_is_logged_and_startup_continues(
    fake_engines: FakeEngines, caplog: pytest.LogCaptureFixture
) -> None:
    """Fails an app that stops on a failed warm-up or logs nothing or a traceback."""
    fake_engines.returns["search"] = RetrievalError("index missing")
    with caplog.at_level(logging.DEBUG):
        start(warm_up=True)
    hits = [r for r in caplog.records if "RetrievalError" in r.getMessage()]
    assert len(hits) == 1


def test_no_warm_up_makes_no_search(fake_engines: FakeEngines) -> None:
    """Fails an app that searches although warm_up is off."""
    start(warm_up=False)
    assert fake_engines.calls == []


@pytest.fixture
def run_calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, dict[str, Any]]]:
    calls: list[tuple[Any, dict[str, Any]]] = []

    def fake_run(app: Any, **kwargs: Any) -> None:
        calls.append((app, kwargs))

    monkeypatch.setattr(uvicorn, "run", fake_run)
    return calls


def test_main_runs_the_server_on_loopback_port_8000(
    monkeypatch: pytest.MonkeyPatch, run_calls: list[Any]
) -> None:
    """Fails a launcher that binds another address or runs another app."""
    assert (entry.HOST, entry.PORT) == ("127.0.0.1", 8000)
    monkeypatch.setattr(orchestrator.startup, "check_startup", lambda path: None)
    with socket.create_server(("127.0.0.1", 0)) as probe:
        free_port = probe.getsockname()[1]
    monkeypatch.setattr(entry, "PORT", free_port)
    assert entry.main([]) == 0
    assert run_calls == [(orchestrator.app.app, {"host": "127.0.0.1", "port": free_port})]


def test_main_reports_a_busy_port_in_one_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], run_calls: list[Any]
) -> None:
    """Fails a launcher that lets uvicorn die with a traceback on a taken port."""
    monkeypatch.setattr(orchestrator.startup, "check_startup", lambda path: None)
    with socket.create_server(("127.0.0.1", 0)) as holder:
        port = holder.getsockname()[1]
        monkeypatch.setattr(entry, "PORT", port)
        assert entry.main([]) == 1
    assert capsys.readouterr().err == f"Port {port} on 127.0.0.1 is already in use.\n"
    assert run_calls == []


def test_main_prints_one_line_and_exits_1_on_a_foreign_database(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], run_calls: list[Any]
) -> None:
    """Fails a launcher that starts the server anyway or prints more than one line."""
    monkeypatch.setenv("DATABASE_URL", FOREIGN_URL)
    assert entry.main([]) == 1
    assert capsys.readouterr().err == DATABASE_MESSAGE + "\n"
    assert run_calls == []


def test_main_reports_an_unwritable_checkpoint_in_one_line(
    capsys: pytest.CaptureFixture[str], run_calls: list[Any], read_only_checkpoint: Path
) -> None:
    """Fails a launcher that skips the checkpoint probe or prints a traceback."""
    assert entry.main([]) == 1
    err = capsys.readouterr().err
    assert re.fullmatch(
        r"The checkpoint database [^\n]+cannot be opened for writing \(\w+\)\.\n", err
    )
    assert run_calls == []


@pytest.fixture
def nothing_starts(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the startup check, the port probe and the server fail the test when called."""

    def refuse(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("main must start nothing")

    monkeypatch.setattr(orchestrator.startup, "check_startup", refuse)
    monkeypatch.setattr(entry, "_port_problem", refuse)
    monkeypatch.setattr(uvicorn, "run", refuse)


@pytest.mark.parametrize("flag", ["--help", "-h"])
def test_main_help_prints_usage_and_starts_nothing(
    flag: str, capsys: pytest.CaptureFixture[str], nothing_starts: None
) -> None:
    """Fails a launcher that starts the server on help, or prints the usage to stderr."""
    assert entry.main([flag]) == 0
    captured = capsys.readouterr()
    assert "python -m orchestrator" in captured.out
    assert "DATABASE_URL" in captured.out
    assert captured.err == ""


@pytest.mark.parametrize(
    "argv", [["--foo"], ["--foo", "--help"], ["--foo", "bar"], ["--help", "--foo"]]
)
def test_main_unknown_argument_is_one_stderr_line_and_starts_nothing(
    argv: list[str], capsys: pytest.CaptureFixture[str], nothing_starts: None
) -> None:
    """Fails a launcher that starts anyway, names another argument or exits other than 2."""
    assert entry.main(argv) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == "Unknown argument: --foo. Run with --help to see the usage.\n"


def test_module_run_exits_1_with_one_stderr_line(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fails a launcher that binds the port before the loopback check."""
    monkeypatch.setenv("DATABASE_URL", FOREIGN_URL)
    done = subprocess.run(
        [sys.executable, "-m", "orchestrator"],
        env=dict(os.environ),
        cwd=REPO_ROOT,
        timeout=SUBPROCESS_LIMIT_S,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 1
    assert done.stderr == DATABASE_MESSAGE + "\n"


@dataclass
class Marker:
    value: int


def test_lifespan_checkpoint_saver_does_not_revive_arbitrary_classes(built: list[Any]) -> None:
    """Fails an app whose own saver serializer revives any class a tampered checkpoint names."""
    with TestClient(create_app(warm_up=False), base_url="http://127.0.0.1"):
        saver = built[0]
        packed = saver.serde.dumps_typed({"x": Marker(3)})
        restored = saver.serde.loads_typed(packed)
    assert not isinstance(restored["x"], Marker)


def test_clarify_then_follow_up_works_through_the_lifespan_saver(
    monkeypatch: pytest.MonkeyPatch,
    stub_llm: Callable[[list[str]], StubLLM],
    fake_engines: FakeEngines,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Fails an app whose restricted saver blocks the state a clarify follow-up must restore."""
    monkeypatch.setattr(orchestrator.graph, "build_graphs", REAL_BUILD_GRAPHS)
    stub_llm(
        [
            plan_json(routes=["sql"], sql_query="vendor_payments"),
            plan_json(routes=["sql"], companies=["Apple"], sql_query="vendor_payments"),
        ]
    )
    thread = "t-serde"
    with caplog.at_level(logging.DEBUG):
        with TestClient(create_app(warm_up=False), base_url="http://127.0.0.1") as client:
            first = client.post(
                "/ask",
                json={"question": "How much did the company pay vendors?", "thread_id": thread},
            )
            second = client.post("/ask", json={"question": "Apple", "thread_id": thread})
    assert first.status_code == 200
    assert first.json()["outcome"] == "clarify"
    assert second.status_code == 200
    assert second.json()["outcome"] == "answered"
    name, args, _ = fake_engines.calls[0]
    assert (name, args[0], args[1]["ticker"]) == ("run_named", "vendor_payments", "AAPL")
    assert "Blocked deserialization" not in caplog.text


def test_owner_and_admin_secrets_leave_the_environment_but_stay_redacted(
    monkeypatch: pytest.MonkeyPatch, saved_logging: None
) -> None:
    """Fails an app that keeps owner or admin credentials in os.environ, or stops redacting them."""
    values = {
        "DATABASE_URL_OWNER": "postgresql://owner:"
        + "own"
        + "-pw-"
        + "1" * 8
        + "@127.0.0.1:5432/x",
        "DATABASE_URL_ADMIN": "postgresql://admin:"
        + "adm"
        + "-pw-"
        + "2" * 8
        + "@127.0.0.1:5432/x",
        "POSTGRES_PASSWORD": "pg" + "-pass-" + "3" * 8,
        "SF_OWNER_PASSWORD": "sf" + "-owner-" + "4" * 8,
    }
    reader = "postgresql://reader:" + "rd" + "-pw-" + "5" * 8 + "@127.0.0.1:5432/x"
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("DATABASE_URL", reader)
    app = create_app(checkpointer=InMemorySaver(), warm_up=False)
    uvicorn.Config(app)
    stream = io.StringIO()
    logging.getLogger("uvicorn").handlers[0].setStream(stream)
    with TestClient(app, base_url="http://127.0.0.1"):
        assert [n for n in HIDDEN_NAMES if n in os.environ] == []
        assert os.environ["DATABASE_URL"] == reader
        logging.getLogger("uvicorn.error").error("values %s end", " ".join(values.values()))
        text = stream.getvalue()
    assert "values" in text
    assert [v for v in values.values() if v in text] == []
    assert {n: os.environ.get(n) for n in HIDDEN_NAMES} == values
