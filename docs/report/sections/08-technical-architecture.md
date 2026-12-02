# 5.8 Technical Architecture

Every claim in this section names the file it comes from. `docs/contracts.md` is the
specification of the interfaces: the code builds to it, and tests check it. Data store names
(D1 to D7) are those of the data flow diagrams in 5.6.

## Overall architecture (layers / services) with an architecture diagram

![Architecture: layers of SovereignFin-3M](../diagrams/out/architecture.png)

SovereignFin-3M is a layered system that runs on one machine. One Python process serves the
API and runs the supervisor and the engines. Two containers hold the databases. The server
calls one service outside the machine, the hosted LLM provider. Every service listens on
127.0.0.1 only (`docker-compose.yml`, `orchestrator/__main__.py:11`).

| Layer | Parts | Files | Responsibility |
|---|---|---|---|
| Presentation | App page; fallback dashboard; explorer | `frontend/web`, `frontend/fallback`, `frontend/explorer` | Show answers, step progress, red flags, data views and the knowledge graph. Every server string is shown as plain text. |
| API (FastAPI on 127.0.0.1:8000) | Ask endpoints; dashboard endpoints; request guards | `orchestrator/app.py`, `stream.py`, `dashboard/routes.py`, `dashboard/shapes.py`, `http_guards.py`, `startup.py` | Check the Host header, the body size and the fields. Run a question. Stream its steps. Serve the read-only dashboard data and the app page. Map every failure to one fixed message. |
| Orchestration (LangGraph supervisor) | Supervisor graph; routing and screening; answer checks; LLM client | `orchestrator/graph.py`, `nodes.py`, `routing.py`, `entities.py`, `safety.py`, `guard_out.py`, `numbers.py`, `evidence.py`, `llm.py` | Screen the question, plan, choose the tools, run them in parallel, write the answer, check it against the evidence and build the chart. |
| Engines | Named SQL; anomaly scores; retrieval; knowledge graph | `database/queries.py`, `rdl_engine`, `rag_engine`, `atlas_kv` | Each engine has one entry module with a fixed contract (`docs/contracts.md#2-engine-apis`). |
| Data on this machine | PostgreSQL 16.16; Qdrant v1.20.2; knowledge-graph files; checkpoints | `docker-compose.yml`, `database/init.sql`, `data/kg`, `data/checkpoints` | Hold the synthetic ERP data and the anomaly scores, the passage index, the graph and the conversation threads. |

The request path goes from top to bottom. A client sends `POST /ask/stream` (or `POST /ask`).
The API calls `graph.answer()`, and the supervisor calls the engines it chose, which read their
stores. The supervisor calls the LLM provider over HTTPS at most twice per question: once for
the plan and once for the answer (`docs/contracts.md#timeouts`). The dashboard endpoints skip
the supervisor and call the named queries directly.

The stores are filled by an offline build, drawn as the bottom band. The commands run in this
order (README, "Run it from scratch"): `data_pipeline` (download, clean, synth), then
`database.rebuild`, `rdl_engine.train`, `rag_engine build-index` and `atlas_kv build`. The
running API never writes the ERP data, the scores, the index or the graph. Its only write
target is the checkpoint database.

## Technology stack and the reason for each choice

The versions below are the constraints in `pyproject.toml`, `docker-compose.yml` and
`frontend/web/package.json`. The exact installed versions are pinned in `uv.lock` and
`frontend/web/package-lock.json`.

| Area | Choice | Reason | Source |
|---|---|---|---|
| Language and runtime | Python 3.13 (`requires-python = "==3.13.*"`) | The data pipeline, the models, the retrieval and the API all use Python libraries, so one language covers the whole back end. | `pyproject.toml` |
| Package manager | uv with a lock file and dependency groups | `uv sync --locked` installs the same versions on every machine and in CI. Each task installs only its own group. | `pyproject.toml`, `uv.lock` |
| HTTP API | FastAPI (>= 0.165.0) on uvicorn (>= 0.54.0) | Request models declared with pydantic give the 422 checks without extra code. The async server can stream server-sent events, and middleware adds the Host and CORS checks. | `pyproject.toml` group `api`, `orchestrator/app.py` |
| Data models | pydantic (>= 2.14.4) | One library checks the HTTP contract, the engine results and the JSON the LLM returns (`Plan`, `Draft`). | `pyproject.toml`, `orchestrator/schemas.py` |
| Orchestration | LangGraph (>= 1.2.24, < 1.3) with the SQLite checkpointer | A state graph with conditional edges runs the chosen tools in parallel. The checkpointer keeps each conversation thread, so a clarify answer can be joined with the next message. SQLite is a single file and needs no server. | `pyproject.toml` group `server` |
| LLM | NVIDIA build API (OpenAI-compatible chat completions), called with httpx (>= 0.28.1) | The hosted models are free and need no GPU on the team's laptops. httpx gives a 20 s limit per attempt. The same client works with any OpenAI-compatible endpoint (`SF_LLM_PROVIDER=openai_compatible`), and a scripted stub (`SF_LLM_PROVIDER=stub`) keeps the tests offline. | README, `orchestrator/llm.py`, `docs/contracts.md#modes-and-errors` |
| Relational database | PostgreSQL 16.16 in Docker, psycopg 3 (>= 3.3.9) | Roles with SELECT-only grants, read-only transactions and a statement timeout protect the data at the database level. psycopg can cancel a running statement from a timer thread. | `docker-compose.yml`, `database/init.sql`, `database/queries.py` |
| Vector database | Qdrant v1.20.2 in Docker, qdrant-client (>= 1.20.0) | Dense and sparse vectors live in one collection, and the server fuses the two result lists by reciprocal rank fusion [4]. It runs on the machine with telemetry turned off. | `docker-compose.yml`, `rag_engine/store.py` |
| Embeddings | fastembed (>= 0.9.1): `BAAI/bge-small-en-v1.5` [5] and `Qdrant/bm25` [3] | Both models are small enough for a CPU. The query-time server reads them from `data/models` and never downloads. | `rag_engine/embedding.py:12` to `:14` |
| Anomaly model | scikit-learn 1.9.1, `HistGradientBoostingClassifier` | A histogram gradient-boosted tree model, a design inspired by LightGBM [10], trains on a CPU in minutes. Tree models remain strong on tabular data [11]. | `pyproject.toml` group `data`, `rdl_engine/gbdt.py:7` |
| Graph neural network (comparison) | PyTorch 2.14.1 (CPU wheels) and PyTorch Geometric 2.8.1 | They train the graph model that the evaluation compares with the trees. The CPU wheel index keeps the download small and gives the same build on Windows and on CI Linux. | `pyproject.toml` group `rdl` and its comment |
| Data files | pandas (>= 3.1.1) and pyarrow (>= 26.0.1) | Parquet files with an explicit schema hold the cleaned 10-K set and the graph triples. | `pyproject.toml`, `docs/contracts.md#cleaned-output-schema` |
| SQL guard | sqlglot (>= 30.34.0) | It parses PostgreSQL into a syntax tree, so the guard checks statement kinds, tables and functions instead of matching text. | `pyproject.toml` group `charts`, `database/charts/sql_guard.py` |
| Containers | Docker Compose with pinned images | One command starts both databases with ports on 127.0.0.1 and named volumes. | `docker-compose.yml` |
| App page | React 19.3.1, TypeScript 6.0.3, Vite 8.3.8 with `vite-plugin-singlefile`, Tailwind CSS 4.3.5, ECharts 6.1.0, sigma 4.0.6 and 3d-force-graph 1.80.2 | The page is built into one HTML file. The API serves that file at `/app`, and it also opens from disk with its recorded snapshot, with no server. | `frontend/web/package.json` |
| Fallback dashboard | Streamlit (>= 1.67.0) | A plain Python page that needs no Node build. It is kept as the fallback interface. | `pyproject.toml` group `ui`, `frontend/fallback/app.py` |
| Tests and quality | pytest (>= 9.2.0), pytest-cov, ruff; Vitest for the page | One gate script runs ruff (lint and format check) and pytest with coverage before each commit. Vitest tests the page. | `pyproject.toml` group `dev`, `scripts/gate.py`, `frontend/web/package.json` |

## Data model / database design

### ERP database (PostgreSQL)

The ERP data are synthetic. `python -m data_pipeline.synth` generates them from a fixed seed,
and `python -m database.rebuild` loads them. The tickers, names and sectors of the 69 companies
come from the reference list `data_pipeline/reference/tickers.csv` (69 rows). Every vendor,
invoice and payment is generated, and no real ERP record is used. The committed snapshot of
the live database, `frontend/web/src/data/snapshot.json` (`summary`, query `dash_summary`),
records 69 companies and 149,286 transactions, with invoice dates from 2022-01-01 to
2023-12-31. The generator's manifest, `data/manifest.json`, records 1,788 vendors; `data/` is
not committed, and the same command writes it again.

The schema is in `database/init.sql`, and the entity-relationship diagram below draws it.

![Entity-relationship diagram of the ERP database](../diagrams/out/er.png)

Each transaction refers to exactly one company and one vendor through a foreign key, while a company or a
vendor can have zero or more transactions. `anomaly_scores` has the composite primary key (`txn_id`,
`model_version`), so a transaction holds at most one score per model version. Every column is NOT NULL except
`paid_on`, which stays null while an invoice is unpaid; the legend shows the read-only access of `sf_reader`.

| Table | Columns (type) | Keys and constraints |
|---|---|---|
| `companies` (`database/init.sql:15`) | `company_id` (smallint), `ticker`, `company_name`, `sector`, `size_tier` (text) | PK `company_id`; `ticker` UNIQUE; `size_tier` in S, M, L |
| `vendors` (`database/init.sql:23`) | `vendor_id` (integer), `vendor_name`, `country`, `category` (text), `onboarded_on` (date), `payment_terms_days` (smallint) | PK `vendor_id`; `vendor_name` UNIQUE; `category` one of 8 values; `payment_terms_days` in 30, 45, 60, 90 |
| `transactions` (`database/init.sql:34`) | `txn_id` (bigint), `company_id`, `vendor_id`, `invoice_number` (text), `invoice_date`, `due_date`, `paid_on` (date, null when unpaid), `amount` (numeric(14,2)), `payment_method` (text) | PK `txn_id`; FK `company_id` to `companies`; FK `vendor_id` to `vendors`; UNIQUE (`vendor_id`, `invoice_number`); `amount` > 0; `due_date` >= `invoice_date`; `payment_method` in ach, wire, check, card |
| `anomaly_scores` (`database/init.sql:48`) | `txn_id` (bigint), `model_version` (text), `score` (real), `reasons` (text[]), `data_snapshot` (bigint), `scored_at` (timestamptz) | PK (`txn_id`, `model_version`); FK `txn_id` to `transactions`; `score` between 0 and 1 |

Two indexes serve the common filters: (`company_id`, `invoice_date`) and `vendor_id`
(`database/init.sql:58` to `:59`).

Two roles own the access rules. `sf_owner` owns the schema and is used only by the offline
loaders and the score writer. `sf_reader` is used by all query-time code. It has SELECT grants
only, also on tables created later (`database/init.sql:61` to `:62`). Its transactions are read-only by
default, and its statements stop after 5 s (`database/init.sql:10` to `:11`). The score writer upserts
with a condition, so it never replaces a score computed from newer data:
`WHERE anomaly_scores.data_snapshot <= EXCLUDED.data_snapshot` (`rdl_engine/store.py:37`).

The query-time code reads the tables only through named, parameterised SQL files in
`database/queries/`: five for the question-answering tools (`company_overview`,
`vendor_payments`, `late_payments`, `top_transactions`, `anomaly_summary`) and eleven `dash_*`
queries for the dashboard. The parameters each query accepts are listed in `QUERY_PARAMS`
(`database/queries.py:36`).

### Other stores

| Store (5.6) | Technology and location | Contents | Written by | Read by |
|---|---|---|---|---|
| D1 Cleaned 10-K file | Parquet, `data/processed/cleaned_10k_reports.parquet` | The 6987 cleaned rows (FR-22), columns as in `docs/contracts.md#cleaned-output-schema` | `data_pipeline` | `rag_engine build-index`, `atlas_kv build` |
| D2 ERP data | CSV files in `data/` and the PostgreSQL tables above | Companies, vendors, transactions | `data_pipeline.synth`, `database.rebuild` | Named queries |
| D3 Passage index | Qdrant collection `tenk_passages` (`rag_engine/store.py:27`) | One point per unique passage: a dense multivector (cosine, best match over 500-token windows) and a sparse BM25 vector with IDF weights, plus a keyword index on `ticker` (`rag_engine/store.py:188` to `:204`) | `rag_engine build-index` | `rag_engine.api.search()` |
| D4 Knowledge graph files | `data/kg/`: `kg_triples.parquet`, `kg_vectors.npy`, `core_triples.parquet`, `kg_fingerprint.json` (`atlas_kv/index.py:16` to `:20`) | Triples (head, relation, tail, ticker, source, source id, confidence, extractor; `atlas_kv/api.py:59`), one vector per triple, and a fingerprint that ties the two files together | `atlas_kv build` | `atlas_kv.api.lookup()`, the dashboard's `kg` shape |
| D5 Anomaly scores | Table `anomaly_scores` in PostgreSQL | One score with its reasons per transaction and model version | `rdl_engine.train` as `sf_owner` | `rdl_engine.api.top_anomalies()`, dashboard queries |
| D6 Thread checkpoints | SQLite, `data/checkpoints/orchestrator.sqlite` (`orchestrator/startup.py:17` to `:19`) | The graph state of each thread, including a pending clarify question | The API (`orchestrator/app.py:131`) | The API |
| D7 Evaluation results | Committed files in `evaluation/` | Per-row results and reports | Evaluation commands | `verify.py`, the dashboard's `results` shape |

## API / interface design

### HTTP API

The HTTP API is specified in `docs/contracts.md`, section 3, and its models are in
`orchestrator/api_contract.py`. A mock server with the same models and canned answers
(`orchestrator/mock_server.py`) lets the page be built without the databases or a key.

| Method and path | Request | Success reply | Error replies |
|---|---|---|---|
| `POST /ask` | `AskRequest`: `question` (1 to 2000 characters after trimming), `mode` (`"cloud"` or `"local"`, default `"cloud"`), `thread_id` (optional, at most 64 characters from `[A-Za-z0-9_-]`) | 200 `AskResponse`: `answer`, `outcome` (answered, not_found, refused or clarify), `citations` (`id`, `source`, `ticker`, `text` of at most 500 characters), `chart` (bar, line, pie or table, at most 500 rows) or null, `route`, `latency_ms`, `mode`, `warnings`, `trace` | 400 foreign Host; 413 body over 32 KiB; 422 invalid body; 503 mode not configured, "LLM unavailable" (with `Retry-After: 20` on a rate limit), "Qdrant unavailable" or "Postgres unavailable"; 500 "Internal error" |
| `POST /ask/stream` | Same as `POST /ask` | 200 `text/event-stream`: `step` events as each step starts and ends, then exactly one `answer` event (the `POST /ask` body) or one `error` event | 400, 413 and 422 as above, sent before the stream starts |
| `GET /health` | None | 200 `{"status": "ok" or "degraded", "components": {"llm", "qdrant", "postgres": "up" or "down"}}` | 400 foreign Host |
| `GET /api/dashboard/{summary, redflags, data, results, kg}` | None | 200 the shape of that name (`docs/contracts.md#dashboard-shapes`) | 503 "Postgres unavailable" or "Knowledge graph unavailable"; 404 another name; 405 another method |
| `GET /api/dashboard/company/{ticker}` | `ticker` matching `^[A-Z]{1,5}(?:-[A-Z])?$` | 200 the company's figures, top flags, late payments and vendors | 422 bad pattern; 404 "Unknown company"; 503 "Postgres unavailable" |
| `GET /app` | None | 200 the built app page | 503 page not built; 500 "Internal error" |

These design rules apply to every route:

- **Fixed error lines.** Each failure has one fixed message that names the failing part and
  never a value. A 422 reply drops the `input` and `ctx` fields, so it never echoes what was sent
  (`orchestrator/http_guards.py:19`).
- **Checks in a fixed order.** The Host check runs first, then the 32 KiB body cap, then the
  field checks (`docs/contracts.md#host-check`, `orchestrator/http_guards.py:17`).
- **Bounded time.** Each LLM attempt is limited to 20 s, with at most 2 retries. Qdrant has 5 s,
  and a PostgreSQL statement has 5 s. The whole request is capped at 90 s
  (`docs/contracts.md#timeouts`).
- **Plain text only.** Every string the server sends is untrusted plain text, and clients never
  render it as HTML or Markdown (`docs/contracts.md#ask-response`).
- **One answering pipeline.** `POST /ask/stream` runs the same steps as `POST /ask`. A client
  that gets 404 or 405, or loses the connection before the first event, may fall back to
  `POST /ask` (`docs/contracts.md#ask-stream`).
- **Cached dashboard shapes.** The dashboard routes are GET only and read-only. A shape is built
  on its first request and kept in memory (`orchestrator/dashboard/routes.py:53`).

### Internal interfaces

The supervisor calls each engine through one function (`docs/contracts.md`, section 2):

- `rag_engine.api.search(query, tickers=None, k=5) -> list[Passage]`
- `database.queries.run_named(name, params) -> list[dict]`
- `rdl_engine.api.top_anomalies(ticker=None, k=10) -> list[AnomalyHit]`
- `atlas_kv.api.lookup(query, tickers=None, k=8) -> list[Fact]`

The LLM client offers `complete_json(system, user, schema, *, tier, mode, deadline,
cancelled)`. It returns a validated pydantic object or raises `LLMError` with one of five kinds
(`docs/contracts.md#llm-client`).

## Security and data privacy (including KVKK where relevant)

### Controls

| Threat | Control | File |
|---|---|---|
| A question changes or leaks data through SQL | No SQL written by a model runs on the request path. The tools run only named, parameterised queries, whose parameters are checked first (`validate_params`). The connection is set read-only (`database/queries.py:228`, `rdl_engine/store.py:135`). The role `sf_reader` has SELECT grants only, read-only transactions by default and a 5 s statement limit. | `database/queries.py:168` and `:215`, `database/init.sql:10` to `:11` and `:61` to `:62` |
| SQL that is not a named query (for example a chart query) | The read-only SQL guard `ensure_read_only()` parses the query with sqlglot (PostgreSQL dialect). It accepts exactly one SELECT or WITH ... SELECT statement, refuses DML, DDL, COPY, CALL and DO anywhere in the tree, and allows only the listed tables and functions. It adds or clamps a LIMIT and checks the rewritten SQL again before returning it. No run-time module imports the guard today, so it is an extra, tested layer and the application does not depend on it (`docs/contracts.md#named-queries`). | `database/charts/sql_guard.py:12` and `:339`, `database/charts/tests/test_sql_guard.py` |
| Injected instructions or exfiltration in a question | `safety.screen()` classes a question as SQL injection, prompt injection or data exfiltration. A match ends the run as refused before any tool or LLM call. | `orchestrator/safety.py:18` and `:228`, `orchestrator/nodes.py:106` |
| An answer leaks a key, a database URL or the prompt | The answer check refuses a draft that holds a secret value, a key-shaped string or the per-process marker placed in the answer prompt. | `orchestrator/guard_out.py:188`, `orchestrator/safety.py:20` and `:304` |
| Keys in logs or replies | Secret values are redacted in every log handler. The owner and admin secrets are removed from the server's environment. Database errors drop the driver text, which could echo the connection string. Keys live only in `.env`, which git ignores. | `orchestrator/app.py:71` and `:91`, `orchestrator/safety.py:363`, `database/queries.py:224` to `:226`, `.gitignore:15` to `:16` |
| A key sent in clear text | An `openai_compatible` URL that uses `http` on a host other than the machine itself is refused when a key is set. | `orchestrator/llm.py:262` to `:263` |
| Requests from other machines or web sites | The API binds 127.0.0.1. The Host check answers 400 to any Host other than 127.0.0.1 or localhost. CORS allows two local origins only. At startup, the server refuses a `DATABASE_URL` or `QDRANT_URL` that does not point to the machine itself. Docker publishes both ports on 127.0.0.1, and Streamlit listens on 127.0.0.1. | `orchestrator/__main__.py:11`, `orchestrator/app.py:64` and `:236`, `orchestrator/mock_server.py:40`, `orchestrator/startup.py:65`, `docker-compose.yml`, `.streamlit/config.toml` |
| Oversized or malformed requests | A body over 32 KiB gets 413 before it is parsed, and an invalid body gets 422. | `orchestrator/http_guards.py:17` and `:45` |
| Server text run as code in a page | Both pages show every answer, citation and error as plain text. | `docs/contracts.md#ask-response`, README |
| A crafted checkpoint | When a checkpoint is read back, only LangGraph's own safe types are rebuilt, never a class that the checkpoint names. | `orchestrator/app.py:130` to `:131` |
| Data sent to third parties by the tools | The query-time server sets `HF_HUB_OFFLINE=1` and turns off LangSmith tracing. Qdrant telemetry and Streamlit usage statistics are also off. | `orchestrator/app.py:13` to `:20`, `docker-compose.yml`, `.streamlit/config.toml` |

### Local-first design: what leaves the machine

Embeddings, Qdrant, PostgreSQL, the anomaly model and the knowledge graph run on the machine
(README, NFR-04). Questions and evidence leave it only in the calls to the LLM provider over
HTTPS. The plan call sends only the question (`orchestrator/prompts.py:62`). The answer call
sends the question and
the evidence chosen for it (`orchestrator/prompts.py:80`). When only SQL rows or anomaly scores
answer the question, a code template writes the answer, so no evidence leaves the machine
(`orchestrator/nodes.py:309` to `:312`). The whole database is never sent. The app page and the
explorer load their fonts from Google Fonts; these requests hold no question and no evidence
(`frontend/web/index.html`, `frontend/explorer/index.html`). The `local` mode,
an Ollama model on the same machine, would keep the question on the machine too. It is a future
option: until it is configured, a `local` request gets 503 "Local mode is not configured on this
machine." (`orchestrator/llm.py:59`).

### KVKK (Law No. 6698 on the Protection of Personal Data)

The KVKK text [32] was reviewed on 2026-11-30 (evidence DR-10 in 5.4). Today the system processes
no real personal data. The ERP data are synthetic, and the 10-K passages are public filings
(NFR-15). The design still follows the three articles that 5.2 names, so that an adopting
organisation (SH-3, the data controller) could load its own records:

- **Article 4: processing that is limited and proportionate to its purpose.** A question reads
  only the columns and rows its named queries select (three of the five have a row limit), and
  the LLM receives only the question and that evidence, never the database.
- **Article 9: transfer abroad.** The call to the hosted LLM provider is the only transfer of
  questions and evidence out of the machine. With synthetic data no personal data are transferred.
  With real invoice and payment records, which can hold personal data, that call becomes a
  transfer that the adopter must cover under Article 9 before using a provider outside Turkey.
  The alternative is the local mode, which is not configured today.
- **Article 12: security measures.** The controls in the table above are the technical
  measures: the read-only role and named queries, services bound to 127.0.0.1, secrets kept out
  of replies and logs, and keys only in a git-ignored `.env`.
