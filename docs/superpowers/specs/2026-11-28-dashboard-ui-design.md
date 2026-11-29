# SovereignFin-3M app UI: red-flags dashboard, agent and knowledge graph

Status: approved by the user (2026-11-28). Owner: the maintainer (afel6).

## Intent

The current UIs (the Streamlit fallback dashboard and the recorded-answers explorer) look like a chat box and
hide the work the system does. The new UI makes that work visible, so the project impresses a professor and a
company audience at first sight. The first screen says one thing: **this catches fraud**. Everything else
backs that up: the data, the agent that answers with proof, the knowledge graph, and the measured results.

## Goals

- A red-flags home screen that makes a strong first impression in under 10 seconds.
- A data dashboard over the synthetic ERP data, the anomaly scores and the measured results.
- An agent tab that answers questions live (on the maintainer's laptop) and shows its work: route, steps,
  sources, chart and checks.
- A knowledge-graph tab drawn as nodes and arrows, smooth and presentable, with a 3D presentation mode.
- One build, two modes: **live** (served by the project's FastAPI app on 127.0.0.1) and **recorded** (the same
  file published as a Claude Artifact, or opened from disk, running on a saved data snapshot).

## Non-goals

- No login, no deployment to a public server, no write actions of any kind.
- Not a replacement for the M6 Streamlit dashboard (`frontend/app.py`, teammate-owned) or for the
  recorded-answers explorer (`frontend/explorer/`, the grader page); both stay.
- No new model, no change to how answers are produced.

## Anti-goals (failure even if it works)

- A number on screen that does not trace to its source, or a limit hidden to look better (in-sample anomaly
  scores, rule-mirroring features, synthetic data must stay visible where the numbers are).
- The recorded mode pretending to be live.
- Server text rendered as HTML or markdown (the plain-text rule, D81).
- A page that hairballs, stutters or breaks at phone width, or that only works on the maintainer's machine.

## Constraints

- **Artifact page contract** (`.team/notes/artifact-page-contract.md`): scripts only from cdnjs, jsDelivr,
  unpkg or the Tailwind CDN; no fetch to any other host; inline JS/CSS is fine; no `<!doctype>/<html>/<head>/
  <body>`; theme tokens for light and dark; works at 400 px; under 16 MB (target under 6 MB).
- **Same origin in live mode**: the page is served by the existing FastAPI app at `/app`, so it calls `/ask`
  and the new read-only `/api/dashboard/*` routes without CORS changes. TrustedHost and the request-size guards
  apply as today.
- **Read-only data access**: named, parameterised queries under the read-only role (`sf_reader`), as all SQL in
  this repo.
- **Windows-first**, low disk (about 7 GB free): keep `node_modules` lean and out of git.
- **Graders never need Node**: the built single file is committed; a CI job rebuilds it and fails if it differs.

## Approaches considered

| | Build | Look | Cost |
|---|---|---|---|
| **A (chosen)** | React 19 + Vite 8 + Tailwind 4 + shadcn/ui, ECharts 6, Sigma.js 4 + graphology (2D WebGL), 3d-force-graph (3D mode), packed into one `index.html` with vite-plugin-singlefile | Polished, artifact-style | Adds Node tooling, a lockfile and a CI job; ~3 MB page |
| B | Same libraries as UMD scripts from the CDNs, no build | Noticeably less polished, hand-made components | No Node; harder to keep tidy |
| C | Upgrade the Streamlit dashboard | Still looks like Streamlit; cannot be an Artifact | Python only |

The user picked **A** (2026-11-28). Library versions are pinned at build time, each at least two weeks old.
The research summary (versions, licences, UMD availability) is in `.team/notes/ui-libraries.md`.

## Design

### Tabs

1. **Red flags** (home).
   - KPI strip: flagged invoices, flagged amount, companies with flags, the most common reason. Each KPI has a
     small "how measured" link to the evidence.
   - Heatmap: flagged invoices by company × month (24 months).
   - Top red flags table: transaction, company, vendor, amount, invoice and payment dates, score, reasons;
     sortable, filterable by company and reason.
   - Reasons breakdown: bar chart of anomaly reasons.
   - Company drawer (click a company anywhere): its flagged invoices, late payments, vendor network mini-graph,
     and an "Ask the agent about this company" button that opens the Agent tab with the question filled in.
   - A visible caveat chip: synthetic data; the score is a rank score; the rule-blind result (D124) next to it.
2. **Data**: spend by sector over time; top vendors (treemap); late-payment rate (sector × month heatmap);
   days-to-pay distribution; model comparison (AUPRC with intervals: rules, fair rules, GBDT, GNN, rule-blind,
   raw-field graph); benchmark (system vs plain RAG, ablations, two-source and held-out sets); retrieval metrics.
   Every panel names its source file or query.
3. **Agent**.
   - Live mode: a question box; each answer card shows the outcome badge, the answer as plain text, route chips
     (10-K, SQL, anomaly, knowledge graph), a step trace (plan → tools → write → check, with times), citations
     that expand to their text, the chart (from the `ChartSpec`), warnings in plain words, and latency.
     Suggested questions as chips.
   - Recorded mode: the same card, fed from recorded answers (benchmark, KG live and full replies), with a
     "Recorded at <commit>" label and no input box pretending to be live.
4. **Knowledge graph**.
   - **3D is the default view on desktop** (user, 2026-11-29): 3d-force-graph with bloom glow, directional
     arrows and moving particles on links, orbit/zoom/drag, camera flies to a clicked node. Node types: company
     (colour by sector), vendor, sector. Edge types: supplied_by, pays_late_to (warning colour),
     shares_vendor_with, operates_in_sector, each with a legend toggle.
   - A "Flat view" toggle switches to Sigma.js 2D WebGL (ForceAtlas2 in a worker) for reading labels. Phones
     (under 760 px), reduced-motion users and browsers without WebGL get the 2D view (canvas fallback if
     WebGL is missing) with a one-line note.
   - Default scope is one company's neighbourhood (no hairball); search, filters by company, sector and
     relation; "show all" with label culling.
   - Click a node: side panel with its facts (triples with source) and "Ask the agent".
5. **Evidence** (small): how it works (architecture diagram), known limits, and the `python verify.py` claims
   table, all sourced.

### Data and modes

- One Python module builds every dashboard data shape (summary KPIs, heatmaps, top-N lists, company detail,
  KG nodes/edges, results) from the read-only DB, the KG files and the committed results files.
- **Live**: FastAPI serves the shapes at `GET /api/dashboard/<name>` (read-only, cached in memory for the
  process) and the page at `GET /app`.
- **Recorded**: a CLI writes the same shapes to one snapshot JSON, which the build inlines into the page.
  The snapshot holds aggregates and top-N lists only, never the 149k raw rows; budget about 2 MB.
- The page picks its mode at start: if `GET /health` on its own origin answers, live; otherwise recorded, with
  a banner that says so.

### Contract changes (additive, backward compatible)

- `/ask` response gains an optional `trace`: a list of `{step, ms, status}` for plan, each tool, write and
  check. The mock server returns a canned trace. The M6 brief gets one line saying the field may appear.
- New read-only routes `/api/dashboard/*` and the static `/app`, documented in `docs/contracts.md`.
- **Live trace streaming** (user, 2026-11-29: "Yes, stream it"): a new `POST /ask/stream` beside `/ask`, which stays
  byte-for-byte unchanged (the evaluation runner and the M6 dashboard keep using it).
  - Same request body, guards and limits as `/ask` (TrustedHost, request size, validation errors as a normal HTTP 422
    before any stream starts, same timeout and safety filter). Reply: `text/event-stream`.
  - Events: `step` with `{"step", "status": "running"}` when a trace step starts and `{"step", "status":
    "ok"|"skipped"|"failed", "ms"}` when it ends; then exactly one final event, either `answer` (data = exactly the
    `/ask` JSON body for that run, `trace` included) or `error` (`{"detail": one plain line}`, the same wording `/ask`
    uses). Nothing follows the final event. All event data is plain text (D81).
  - A client that disconnects cancels the run. The mock server streams its canned trace with short delays.
  - The Agent tab in live mode uses the stream: each pipeline step lights when its event arrives, with its real time. It
    falls back to `/ask` when the stream route is missing or the connection fails before the first event, and never
    shows a step the server did not send. Recorded mode is unchanged ("Replay the trace" uses the recorded times).

### Quality bars

- First meaningful paint under 2 s on the maintainer's laptop in live mode; graph interaction at 30 fps or more
  on the default view.
- WCAG AA contrast in both themes; keyboard reachable; respects reduced motion; works at 400 px (the graph
  degrades to a list plus mini-graph on phones).
- Every number traces to a query or a committed file; a test compares the page's results numbers with
  `verify.py`'s claims.

### Tests

- Backend: unit tests for every data shape (fixtures), integration tests on the real DB, route tests with
  TestClient, and a test that the snapshot equals the live shapes for the same data.
- Frontend: Vitest + Testing Library for data transforms and components; a check that no server string goes
  through `dangerouslySetInnerHTML`; a bundle-size check.
- End to end: drive the live app and the recorded file in a browser at 1280 and 400 px, light and dark; then
  publish the Artifact and check it once there.

## Team and order

1. **uiux**: design direction, tokens, layouts for the five tabs (a clickable mock first).
2. **backend + database** (parallel): data shapes module, named aggregate queries, `/api/dashboard/*`, `/app`
   static route, `trace` in `/ask`.
3. **frontend**: the Vite app, built to one file, wired to both modes.
4. **testing**: whole-stack check (both modes, both widths, both themes); then **docs** (README, contract,
   slides).
5. The maintainer publishes the Artifact. The wave-3 evaluation re-run waits until this code lands, so the
   public snapshot still holds exactly the code that produced the numbers.

## Left to the builders

Exact visual identity (within the artifact design guidance), panel-by-panel chart choices, component
structure, how the trace is collected inside the graph, label-culling thresholds, and test layout.
