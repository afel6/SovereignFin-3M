# AGENTS.md

A short section for graders, then the repository rules for coding agents. Read this file before any change.

## For graders

Run these from the repository root. The claims table and details are in [README.md](README.md#for-graders).

- `python verify.py`: run it with plain `python`, not through `uv run`; only `verify.py` runs on any Python 3.11 or newer (the rest of the repository's Python code needs Python 3.13). Standard library only: no install, no network, no keys, about 1 s. It recomputes the 72 headline claims from committed per-row files, prints PASS/FAIL per claim and exits 0 only if all pass. `python verify.py --list` prints the claims table.
- Offline test suite: `pip install uv`, then `uv sync --all-groups --locked`, then `uv run pytest`. It needs Python 3.13 (uv downloads it when it is missing) and installs PyTorch CPU wheels; the tests take about 6 minutes on a quiet machine after the install. The LLM is stubbed, so no key, Docker or database is needed.
- Recorded answers: open [frontend/explorer/index.html](frontend/explorer/index.html) in a browser (no server). It replays answers recorded from the live system and does not call the API.
- App page: open [frontend/web/dist/index.html](frontend/web/dist/index.html) in a browser (no server). It shows the recorded snapshot.
- Finance dashboards preview: open [frontend/finance-preview/index.html](frontend/finance-preview/index.html) in a browser (no server). It shows figures read once from the demo database (synthetic payables, real company names) as of 31 Dec 2023; the live dashboards are planned. The page, the finance Console, also runs live at `/finance` on the live system's API (<http://127.0.0.1:8000/finance>): there it sends free questions to the agent and shows the interactive knowledge graph from the server, while its dashboards keep the figures read once.
- Online demo: <https://afel6.github.io/SovereignFin-3M/> serves these three pages with no server behind them: recorded answers on the first two, the figures read once on the finance preview.
- The live system is optional and needs Docker and a free NVIDIA build API key: see [Run it from scratch](README.md#run-it-from-scratch).

## All agents

### Project

SovereignFin-3M is a local-first financial question-answering engine (university project).
A FastAPI endpoint (`/ask`) runs a LangGraph supervisor that routes a question to retrieval over SEC 10-K question/answer snippets (Qdrant), named read-only SQL over a synthetic ERP database (PostgreSQL), stored anomaly scores from a gradient-boosted tree model (a graph neural network was evaluated and scored lower), and knowledge-graph fact retrieval, then returns a cited answer with an optional chart.
The LLM is a free hosted OpenAI-compatible API (NVIDIA build API by default); everything else runs locally.

### Setup and commands

- Use Python 3.13 and uv. Run every command through `uv run`.
- Install with `uv sync --group <group>`. The `dev` group is installed by default; `uv sync --all-groups` installs everything.
- Run `uv run python scripts/gate.py` before every commit. It checks the lock file, runs `ruff check`, `ruff format --check` and pytest with coverage.
- Lint with `uv run ruff check .` and format with `uv run ruff format .`.

### Tests

- Write the failing pytest test first, then the code.
- Mark tests that need PostgreSQL with `integration` and tests that need downloaded data or models with `needs_data`. Both are deselected by default; run them with `uv run --env-file .env pytest -m "integration or needs_data" <path>`.
- Express every condition through a marker or a fixture; the repository has no `skip`, `skipif`, `importorskip` or `xfail`.
- Keep tests offline: set `SF_LLM_PROVIDER=stub` for the LLM, and use `httpx.MockTransport` or FastAPI's `TestClient` for HTTP.

### Contracts

- `docs/contracts.md` is the source of truth for data schemas, Python signatures, the HTTP API, SQL tables and environment variables. Build to it exactly.

### Secrets

- Keep keys only in a local `.env` (git-ignored). `.env.example` lists names only.
- Keep keys and database URLs out of prints, logs and error messages.
- Build fake key strings in tests by concatenation, because CI's secret scan rejects key-shaped strings.

### Code

- Make code Windows-safe: use `pathlib`, pass `encoding="utf-8"` on every text read and write, write `"\n"` line endings, and keep absolute paths and backslashes out of code. Write scripts in Python, not shell.
- Write SQL with parameters only (psycopg `%s` or `%(name)s`). Pass values as parameters and keep them out of SQL text.
- Use the read-only `DATABASE_URL` in query-time code.
- Make CLIs print one friendly line and exit non-zero on an expected failure.
- Keep functions under 50 lines, nesting at most 4 levels deep and files to about 400 lines; pull request reviews grade code against these limits.

### Commits

- Use conventional commits: `feat(scope): ...`, `fix`, `test`, `docs`, `refactor`, `chore`.

## Contributor branches (mN/*)

Applies when `git branch --show-current` starts with `m2/` through `m8/`.

- Read your task brief, `docs/tasks/MN-*.md` (N is the number in your branch name), and follow it.
- Change only files under the paths in the brief's "Allowed paths" list. CI rejects a pull request that touches any other path.
- Treat the contracts in `docs/contracts.md` as fixed. When one blocks you, stop and ask the contributor to open an issue that proposes the change.
- Leave these files to the maintainer: every `api.py`, `orchestrator/api_contract.py`, `pyproject.toml`, `uv.lock`, `.github/`, `scripts/`, `docker-compose.yml`, `.env.example`, `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`. When you need a dependency, ask the contributor to open an issue.
- Put tests inside your allowed path, for example `data_pipeline/clean/tests/`.
- Keep each pull request to one concern and under about 400 changed lines.
- State in the pull request body what the agent generated, what the contributor verified by hand, and how to run it. The template asks for this.
- Before the pull request, run `uv run pytest <your path>`, then the gate.
- Keep your branch current: `git switch main && git pull`, then merge `main` into your branch.
