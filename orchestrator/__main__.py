"""Run the API server on 127.0.0.1:8000: `uv run --env-file .env python -m orchestrator`."""

import errno
import socket
import sys

import uvicorn

from orchestrator import startup

APP_MODULE = "orchestrator.app"
HOST = "127.0.0.1"
PORT = 8000
PORT_IN_USE = "Port {port} on {host} is already in use."
PORT_UNAVAILABLE = "Cannot listen on {host}:{port} ({error})."
HELP_FLAGS = ("--help", "-h")
UNKNOWN_ARGUMENT = "Unknown argument: {argument}. Run with --help to see the usage."
USAGE = f"""Usage: uv run --env-file .env python -m orchestrator

Runs the question-answering API server on {HOST}:{PORT}.
The command takes no options besides --help.

Environment variables the server reads:
  DATABASE_URL        read-only PostgreSQL URL; must point to 127.0.0.1 when set
  QDRANT_URL          Qdrant URL; must point to 127.0.0.1 when set
  SF_LLM_PROVIDER     language model provider (nvidia by default, stub for offline runs)
  NVIDIA_API_KEY      key for the hosted language model"""


def _port_problem() -> str | None:
    """One friendly line when the server cannot listen on HOST:PORT, else None."""
    # ponytail: probe-then-bind race; a process taking the port in between gets uvicorn's own
    # bind error line. Pass an already bound socket to uvicorn if that window ever matters.
    try:
        socket.create_server((HOST, PORT)).close()
    except OSError as error:
        template = PORT_IN_USE if error.errno == errno.EADDRINUSE else PORT_UNAVAILABLE
        return template.format(host=HOST, port=PORT, error=type(error).__name__)
    return None


def _check_startup() -> None:
    """Run the startup checks without loading the app. When the app module is already loaded in
    this process, its own check runs instead, on the checkpoint database its lifespan opens."""
    server = sys.modules.get(APP_MODULE)
    if server is None:
        startup.check_startup(startup.CHECKPOINT_PATH)
    else:
        server.check_startup()


def _first_unknown(args: list[str]) -> str:
    """The first argument that is not a help flag (the first one when all are)."""
    return next((arg for arg in args if arg not in HELP_FLAGS), args[0])


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args:
        if list(args) in ([flag] for flag in HELP_FLAGS):
            sys.stdout.write(USAGE + "\n")
            return 0
        sys.stderr.write(UNKNOWN_ARGUMENT.format(argument=_first_unknown(args)) + "\n")
        return 2
    try:
        _check_startup()
    except startup.StartupError as error:
        sys.stderr.write(f"{error}\n")
        return 1
    problem = _port_problem()
    if problem is not None:
        sys.stderr.write(f"{problem}\n")
        return 1
    # Loaded only now: its native libraries may print as they load, and a refused start is
    # exactly one stderr line.
    from orchestrator import app as server

    uvicorn.run(server.app, host=HOST, port=PORT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
