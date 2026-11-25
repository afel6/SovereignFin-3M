"""Run the API server on 127.0.0.1:8000: `uv run --env-file .env python -m orchestrator`."""

import errno
import socket
import sys

import uvicorn

from orchestrator import app as server

HOST = "127.0.0.1"
PORT = 8000
PORT_IN_USE = "Port {port} on {host} is already in use."
PORT_UNAVAILABLE = "Cannot listen on {host}:{port} ({error})."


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


def main() -> int:
    try:
        server.check_startup()
    except server.StartupError as error:
        sys.stderr.write(f"{error}\n")
        return 1
    problem = _port_problem()
    if problem is not None:
        sys.stderr.write(f"{problem}\n")
        return 1
    uvicorn.run(server.app, host=HOST, port=PORT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
