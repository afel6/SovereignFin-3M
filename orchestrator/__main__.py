"""Run the API server on 127.0.0.1:8000: `uv run --env-file .env python -m orchestrator`."""

import sys

import uvicorn

from orchestrator import app as server

HOST = "127.0.0.1"
PORT = 8000


def main() -> int:
    try:
        server.check_startup()
    except server.StartupError as error:
        sys.stderr.write(f"{error}\n")
        return 1
    uvicorn.run(server.app, host=HOST, port=PORT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
