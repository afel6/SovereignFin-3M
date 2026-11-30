"""The checks that must pass before the API server starts: the database and the vector store are
on this machine, and the checkpoint database can be written.

Kept apart from orchestrator.app so the launcher can run them, and refuse a start in one stderr
line, before the app, the graph and the vector store client are loaded.
"""

import os
import sqlite3
from pathlib import Path
from urllib.parse import urlsplit

from psycopg.conninfo import conninfo_to_dict

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
LIBPQ_OVERRIDES = ("PGHOSTADDR", "PGSERVICE")
CHECKPOINT_PATH = (
    Path(__file__).resolve().parents[1] / "data" / "checkpoints" / "orchestrator.sqlite"
)
NOT_LOOPBACK = "{key} must point to 127.0.0.1"
CHECKPOINT_FOLDER_FAILED = "The checkpoint folder data/checkpoints cannot be created ({error})."
CHECKPOINT_FILE_FAILED = (
    "The checkpoint database data/checkpoints/orchestrator.sqlite "
    "cannot be opened for writing ({error})."
)


class StartupError(RuntimeError):
    """The server cannot start safely; the message is one friendly line."""


def _not_loopback(key: str) -> StartupError:
    return StartupError(NOT_LOOPBACK.format(key=key))


def _entries_are_loopback(value: str) -> bool:
    return all(entry in LOOPBACK_HOSTS for entry in value.split(","))


def _check_database_url(url: str) -> None:
    for name in LIBPQ_OVERRIDES:
        if name in os.environ:
            raise _not_loopback(name)
    try:
        parts = conninfo_to_dict(url)
    except Exception:
        raise _not_loopback("DATABASE_URL") from None
    if "service" in parts or "host" not in parts:
        raise _not_loopback("DATABASE_URL")
    if not _entries_are_loopback(str(parts["host"])):
        raise _not_loopback("DATABASE_URL")
    if "hostaddr" in parts and not _entries_are_loopback(str(parts["hostaddr"])):
        raise _not_loopback("DATABASE_URL")


def _check_qdrant_url(url: str) -> None:
    try:
        host = urlsplit(url).hostname
    except ValueError:
        raise _not_loopback("QDRANT_URL") from None
    if host not in LOOPBACK_HOSTS:
        raise _not_loopback("QDRANT_URL")


def check_loopback() -> None:
    """Refuse to start when the database or vector store is not on this machine."""
    if url := os.environ.get("DATABASE_URL", ""):
        _check_database_url(url)
    if qdrant := os.environ.get("QDRANT_URL", ""):
        _check_qdrant_url(qdrant)


def open_checkpoint_db(path: Path) -> sqlite3.Connection:
    """Open the checkpoint database at `path` and prove it can be written."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise StartupError(CHECKPOINT_FOLDER_FAILED.format(error=type(exc).__name__)) from None
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(path, check_same_thread=False)
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("CREATE TABLE sf_write_probe (x)")
        conn.rollback()
    except (sqlite3.Error, OSError) as exc:
        if conn is not None:
            conn.close()
        raise StartupError(CHECKPOINT_FILE_FAILED.format(error=type(exc).__name__)) from None
    return conn


def check_startup(checkpoint_path: Path) -> None:
    """Run the checks that must pass before the server binds its port."""
    check_loopback()
    open_checkpoint_db(checkpoint_path).close()
