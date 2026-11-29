# App UI (red flags, data, agent, knowledge graph) Implementation Plan

> **For agentic workers:** executed by section-team sections (uiux, database, backend, frontend, devops, testing, docs), one job per task, each with tests first and its own reviewer gate. Steps use checkbox (`- [ ]`) syntax.

**Goal:** a single-file web app with five tabs that shows fraud red flags first, runs live on 127.0.0.1 and as a recorded Claude Artifact.
**Architecture:** one Python module builds every dashboard data shape; FastAPI serves them live and a CLI freezes them into a snapshot; a Vite/React app consumes either source and builds to one inlined HTML file.
**Tech Stack:** Python 3.13/FastAPI/psycopg (existing); Node LTS, Vite 8, React 19, TypeScript, Tailwind 4, shadcn/ui, ECharts 6, Sigma.js 4 + graphology, 3d-force-graph, Vitest, vite-plugin-singlefile.
**Spec:** docs/superpowers/specs/2026-11-28-dashboard-ui-design.md

## Global Constraints

- Artifact page contract: `.team/notes/artifact-page-contract.md` (CDN allowlist, no fetch to other hosts, no doctype/html/head/body, theme tokens, 400 px, under 16 MB; target under 6 MB).
- Library versions pinned exactly, each at least two weeks old (`.team/notes/ui-libraries.md`); MIT/Apache/BSD/ISC only.
- Read-only SQL via named, parameterised queries under `sf_reader`; snapshot holds aggregates and top-N only, budget about 2 MB.
- Server strings render as plain text (D81): no `dangerouslySetInnerHTML`, no markdown rendering.
- Every on-screen number traces to a query or committed file; results numbers equal `verify.py` claims.
- Graders never need Node: `frontend/web/dist/index.html` is committed; CI rebuilds it and fails on a diff.
- Windows-safe; `node_modules` git-ignored; repo rules from AGENTS.md (functions < 50 lines, files ~400 lines).

## Review Focus

1. Live mode with the DB or LLM down: the page stays usable, says what is down, and offers recorded data. Test in Task 4: mocked `/health` failure → banner + recorded mode.
2. "Show all" on 6,447 facts: no freeze. Test in Task 4: graph builder caps visible labels and node count by default (assert counts).
3. Server text containing `<b>`, `**x**`, `[link](http://…)`: shown literally. Test in Task 4 (component) and Task 3 (API returns raw text).
4. Phone width 400 px: no sideways scroll; graph degrades to list + mini-graph. Browser check in Task 6.
5. WebGL unavailable (Artifact iframe, old GPU): 2D canvas fallback with a one-line note. Test in Task 4: force the WebGL probe false → fallback renders.

---

### Task 1 (uiux): design direction and clickable mock
**Files:** Create `.team/notes/ui-design.md`, `frontend/web/design/mock.html` (static, throwaway, not shipped).
- [ ] Pick the visual identity per the spec's anti-goals and the artifact design guidance; define tokens (colour light/dark, type scale, spacing, semantic red/amber/green for risk) in ui-design.md.
- [ ] Mock all five tabs at 1280 and 400 px with real numbers from `python verify.py --list` and the DB; screenshots under `.team/reports/2026-11-28/ui-mock-*.png`.
- [ ] Check: main approves the mock before Task 4 starts.

### Task 2 (database): named aggregate queries
**Files:** Create `database/queries/dash_summary.sql`, `dash_flag_heatmap.sql`, `dash_top_flags.sql`, `dash_flag_reasons.sql`, `dash_company.sql`, `dash_spend_sector_month.sql`, `dash_top_vendors.sql`, `dash_late_rate.sql`, `dash_days_to_pay.sql`; modify `database/queries.py` (register them); tests in `database/tests/`.
**Interfaces — Produces:** the existing named-query runner for each name above; `dash_top_flags(limit:int, ticker:str|None)`, `dash_company(ticker:str)`, the others take no params. "Flagged" = the same flag rule `anomaly_summary` uses (same threshold).
- [ ] Failing unit tests for SQL shape; integration tests on the real DB with known values (total flagged count equals `anomaly_summary` summed over companies).
- [ ] Implement; each query under 5 s on the full DB (assert in the integration test).
- [ ] Commit `feat(database): add named dashboard aggregate queries`.

### Task 3 (backend): data shapes, routes, snapshot CLI, /app, trace
**Files:** Create `orchestrator/dashboard/__init__.py`, `shapes.py`, `routes.py`, `__main__.py`, tests `orchestrator/tests/test_dashboard_*.py`; modify `orchestrator/app.py` (include router, `/app`), `orchestrator/api_contract.py` (trace), the graph to record steps, `orchestrator/mock_server.py` (canned trace).
**Interfaces — Consumes:** Task 2 queries; `atlas_kv` KG files; `verify.CLAIMS`; evaluation results files.
**Produces:**
- `build_shape(name: Literal["summary","redflags","data","results","kg"], **params) -> dict`, `build_company(ticker: str) -> dict`, `build_snapshot() -> dict` = `{"summary", "redflags", "data", "results", "kg", "companies": {ticker: …}, "generated_at": iso, "code_version": sha}`.
- Routes: `GET /api/dashboard/{summary|redflags|data|results|kg}`, `GET /api/dashboard/company/{ticker}` (404 unknown, 422 malformed), `GET /app` → `frontend/web/dist/index.html` (503 with one line if missing).
- `kg` shape: `{"nodes":[{"id","label","type":"company|vendor|sector","sector"?}], "edges":[{"source","target","relation","source_ref"}]}`.
- `AskResponse.trace: list[TraceStep] | None = None`; `TraceStep = {step: "plan"|"rag"|"sql"|"anomaly"|"kg"|"write"|"check"|"chart", ms: int >= 0, status: "ok"|"skipped"|"failed"}`.
- CLI: `uv run --no-sync --env-file .env python -m orchestrator.dashboard snapshot --out frontend/web/src/data/snapshot.json` (deterministic: same DB → same bytes except `generated_at`).
- [ ] Failing tests: each shape on fixtures; snapshot == live shapes for the same data; route statuses (200/404/422/503); TrustedHost enforced on new routes; trace present and ordered, other `/ask` fields unchanged; snapshot under 2 MB.
- [ ] Implement; integration test on the real DB; gate green; commit `feat(orchestrator): add dashboard data routes, snapshot CLI and answer trace`.

### Task 4 (frontend): the app
**Files:** Create `frontend/web/` (package.json with exact pins, package-lock.json, vite.config.ts, tsconfig, `src/{main.tsx, app/, tabs/{RedFlags,Data,Agent,Graph,Evidence}.tsx, lib/{source.ts, plaintext.ts, graph.ts, charts.ts}, data/snapshot.json}`, tests `src/**/*.test.tsx`), output `frontend/web/dist/index.html`; modify `.gitignore` (`frontend/web/node_modules/`).
**Interfaces — Consumes:** Task 3 routes and snapshot shape; Task 1 tokens.
**Produces:** `detectMode(): Promise<"live"|"recorded">` (GET `/health` on own origin, 8 s timeout (was 1.5 s; D150)); `getShape(name)`, `getCompany(ticker)`, `ask(question)` (live only).
- [ ] Failing Vitest tests: Review Focus 1, 2, 3, 5; recorded mode never shows a live input; results numbers equal the snapshot's verify claims; no `dangerouslySetInnerHTML` in `src`.
- [ ] Implement the five tabs per the spec and Task 1 design; 3D mode lazy-loaded.
- [ ] `npm run build` → one `dist/index.html` under 6 MB passing the artifact contract checks; commit `feat(ui): add the single-file app UI`.

### Task 5 (devops): CI and tooling
**Files:** `.github/workflows/ci.yml` (new `web` job: pinned setup-node LTS, `npm ci`, `npm test`, `npm run build`, `git diff --exit-code frontend/web/dist/index.html`); path guard: `frontend/web/**` maintainer-owned for M6; `.team/notes/devops-ci.md`.
- [ ] Same commands green locally; commit `ci: build and check the app UI`.

### Task 6 (testing): whole-stack check
- [ ] Live: API up, `/app` all tabs at 1280/400 px, light/dark; ask a 10-K, an SQL red-flag and a KG question; trace visible; DB-down banner. Recorded: `dist/index.html` from disk. Gate green; screenshots.

### Task 7 (docs) and publish (main)
- [ ] README (run `/app`, screenshots), `docs/contracts.md` (trace, routes), M6 brief line on `trace`, slides demo slide. Main publishes `frontend/web/dist/index.html` as the Artifact and checks it once.
