# 5.7 Software Design

The design models in this section are drawn from the code in the repository. Their PlantUML
sources are in `docs/report/diagrams/src/`, and one command renders them all
(`uv run --no-sync python docs/report/diagrams/render.py`). Actor and use case IDs come from the
analysis catalogue, `docs/report/model/catalogue.md`.

Most of the code is Python modules of functions rather than classes. The diagrams show such a
module as a class with the stereotype `<<module>>` and its main functions. A second stereotype
names the file inside the package, so `<<TypedDict, state>>` means a TypedDict in
`orchestrator/state.py`.

## UML Class diagram

The class model is split into two figures so that each stays readable at page width.

### Part 1: the question-answering graph

![Class diagram, part 1: the question-answering graph](../diagrams/out/class.png)

- The `graph` module compiles the question-answering graph twice (`orchestrator/graph.py:157`):
  once without a checkpointer and once with the SQLite checkpointer. The two results are kept
  in the `Graphs` dataclass (`orchestrator/graph.py:79`). `answer()` runs one `AskRequest` and
  returns one `AskResponse` (`orchestrator/graph.py:206`). It uses the stateless graph when the
  request has no thread id and the persistent graph when it has one.
- `AskRequest` and `AskResponse` are the pydantic models of the HTTP API
  (`orchestrator/api_contract.py:43` and `:83`).
- The `nodes` module holds the steps of the graph: `guard_in_node`, `plan_node`, the four tool
  nodes (`rag_node`, `sql_node`, `anomaly_node`, `kg_node`), `synthesize_node`,
  `guard_out_node`, `chart_node` and `finish_node`. Each step reads the shared `AskState` and
  returns the keys it changes. `AskState` is a TypedDict (`orchestrator/state.py:93`).
  `RunContext` (`orchestrator/state.py:116`) carries what one run needs but does not store:
  the mode, the deadline, the trace and the cancel flag.
- Each tool node writes one `ToolResult` (evidence items, rows for a chart, the chart kind and
  warnings). `AskState` therefore holds zero to four tool results, one per route that ran. Each
  `Evidence` item has an id, a source, a ticker and its text (`orchestrator/state.py:20`).
- `routing.decide()` returns a `Decision` (`orchestrator/routing.py:86`). A decision either ends
  the run early (refused, clarify or not_found) or lists the routes and the SQL and anomaly calls
  to make.
- `llm.complete_json()` checks the provider's JSON reply against a pydantic schema: `Plan` for
  the fast tier and `Draft` for the strong tier (`orchestrator/schemas.py:23` and `:41`).
- `guard_out.check()` checks a draft against its evidence (`orchestrator/guard_out.py:183`).
  `guard_out.seal()` returns a copy of the final result that obeys the reply rules: an answered
  result with no citation becomes not_found, and any other outcome loses its citations and chart
  (`orchestrator/guard_out.py:225`).
- The engines are shown by their entry functions only. Part 2 shows them in full.
- The SQL guard (`database/charts/sql_guard.py`) is drawn without a link: no request path calls
  it. Section 5.8 explains why.

### Part 2: retrieval, SQL, anomaly scores and the knowledge graph

![Class diagram, part 2: retrieval, SQL, anomaly scores, knowledge graph](../diagrams/out/class-engines.png)

- **Retrieval** (`rag_engine`). `search()` returns `Passage` objects (`rag_engine/api.py:30`).
  The query is embedded through the `Embedder` protocol (`rag_engine/embedding.py:26`).
  `FastEmbedder` (`rag_engine/embedding.py:68`) is its implementation. The shared instance
  from `get_embedder()` reads local model files only and never downloads
  (`rag_engine/embedding.py:115`). A Qdrant failure raises `RetrievalError` (`rag_engine/store.py:46`).
- **Named SQL** (`database`). `run_named()` runs one of the named queries
  (`database/queries.py:215`). Its errors share the base class `QueryError`;
  `QueryParamsError` and `DatabaseUnavailableError` are two of its subclasses
  (`database/queries.py:76`, `:84` and `:92`). The SQL guard raises `UnsafeSQLError`.
- **Anomaly scores** (`rdl_engine`). `top_anomalies()` returns `AnomalyHit` objects with the
  stored score, the reasons and the model version (`rdl_engine/api.py:11` and `:36`).
- **Knowledge graph** (`atlas_kv`). `lookup()` searches the `KGIndex` (`atlas_kv/index.py:26`)
  and returns `Fact` objects (`atlas_kv/api.py:79`). A `Triple` (`atlas_kv/api.py:59`) has one
  of the 12 values of the `Relation` enum (`atlas_kv/schema.py:6`). When the graph files are
  missing or do not match each other, `KGNotBuiltError` is raised (`atlas_kv/api.py:89`). The
  index uses the same embedder as retrieval for its query vectors (`atlas_kv/index.py:54`).

## UML Sequence diagram(s)

The two sequence diagrams are included as SVG renders, so their small text stays sharp when
the page is zoomed.

### Sequence diagram: a question through POST /ask/stream

![Sequence diagram: a question through POST /ask/stream](../diagrams/out/sequence-ask.svg)

This diagram shows UC-01 (Ask a financial question) for the financial analyst (ACT-1).

1. The app page (`frontend/web/src/lib/stream.ts`) sends the question, the mode and an optional
   thread id to `POST /ask/stream`. A body over 32 KiB gets 413 and an invalid body gets 422
   before any stream starts.
2. `orchestrator/app.py` checks that the chosen mode is configured. It then sets the graph
   deadline 88 s ahead (`orchestrator/app.py:62`) and runs `graph.answer()` on a worker thread
   (`orchestrator/app.py:191`).
3. `guard_in_node` joins a pending clarify question when the new message only names a
   company. It then screens the question (`orchestrator/nodes.py:83`). A match ends the run as refused, and
   no LLM call is made.
4. `plan_node` asks the fast model for a `Plan`, links the company names to tickers and calls
   `routing.decide()` (`orchestrator/nodes.py:128`).
5. The chosen tools run in parallel: hybrid retrieval in Qdrant, named SQL in PostgreSQL as the
   read-only role, stored anomaly scores, and knowledge-graph facts.
6. `synthesize_node` writes the draft (`orchestrator/nodes.py:297`). When only SQL or anomaly
   evidence is used, a code template writes it with no LLM call. When 10-K passages or graph
   facts are used, the strong model writes it from the numbered evidence `[E1]`, `[E2]` and so
   on.
7. `guard_out.check()` drops every sentence whose figures its cited evidence does not hold. It
   ends with answered (with citations), not_found, or refused when the text would leak a secret.
8. `chart_node` builds a chart from cited rows, and `finish_node` seals the result.
9. Every step start and end goes to the page as an SSE `step` event while the run goes on;
   the steps that did not run are sent as skipped just before the answer. The run ends with one
   `answer` event, or one `error` event when the LLM, Qdrant or PostgreSQL is
   unavailable.

`POST /ask` runs the same steps and sends one JSON reply at the end.

### Sequence diagram: the Red flags tab

![Sequence diagram: the Red flags tab and GET /api/dashboard/redflags](../diagrams/out/sequence-redflags.svg)

This diagram shows UC-06 (Review red flags) for the risk reviewer (ACT-2).

1. The reviewer opens `http://127.0.0.1:8000/app`, and the server returns the built page
   (`orchestrator/dashboard/routes.py:84`).
2. The page calls `probeHealth()` (`frontend/web/src/lib/source.ts:62`). If `GET /health`
   answers, the page runs in live mode. If there is no health reply (on GitHub Pages the request
   gets a 404), or the page was opened from disk, it runs in recorded mode.
3. In live mode the tab asks for `GET /api/dashboard/redflags`. On the first request the route
   builds the shape from the dashboard's named queries under the read-only role. Each of these
   queries binds the flag threshold 0.5 itself. The route then keeps the JSON bytes in memory
   (`orchestrator/dashboard/routes.py:53` to `:58`). Later requests get the cached bytes.
4. When PostgreSQL fails, the route answers 503 "Postgres unavailable". The page then shows its
   built-in snapshot and keeps the error, so the reviewer sees that the data are recorded.
5. Opening a company calls `getCompany()` (`frontend/web/src/lib/source.ts:85`), which in live
   mode asks for `GET /api/dashboard/company/{ticker}`. A ticker that is not listed gets 404
   "Unknown company".

## UML State Machine diagram(s)

![State machine diagram: one question, with clarify turns](../diagrams/out/state-question.png)

The state machine follows one question from the request to its outcome.

- **Running** has seven sub-states, one per group of graph steps: Screening, Planning,
  Gathering evidence, Drafting, Checking, Charting and Sealing. The guards on its exits are the
  conditional edges of the graph (`orchestrator/graph.py:141` to `:154`). A screen match or a
  harmful plan goes straight to Sealing as refused. An overview or vendor-payments question that
  names no company goes there as clarify (`orchestrator/routing.py:26`). A period the data do
  not cover goes there as not_found. A draft with no evidence also goes there as not_found.
- **Answered**, **Not found** and **Refused** are final states. An answered reply always has at
  least one citation (`docs/contracts.md#ask-response`).
- **Awaiting the company** is the clarify outcome. `finish_node` keeps the question as
  `pending_question` (`orchestrator/nodes.py:368`). Only the persistent graph saves it, in the
  thread's checkpoint, so this state lasts only when the request had a thread id. The next
  message on the same thread enters Running again. If that message only names a company, with
  at most filler words or a year (`orchestrator/followup.py:36`), the two texts are joined. Otherwise the new message is asked
  alone. Two turns on the same thread never run at the same time: a turn waits for the thread's
  lock (`orchestrator/graph.py:180`).
- **Failed** is reached by an exception. `_map_error()` (`orchestrator/app.py:162`) turns
  `LLMError` into 503 "LLM unavailable", `RetrievalError` into 503 "Qdrant unavailable" and
  `QueryError` into 503 "Postgres unavailable". The graph's own deadline is 88 s
  (`orchestrator/app.py:62`), inside the 90 s cap of the whole request (`orchestrator/app.py:61`).
  So the graph normally stops itself with a timeout `LLMError` before the cap is reached. If the
  cap is reached first, the reply is also 503 "LLM unavailable" (`orchestrator/app.py:196` to `:197`).

## UML Component diagram

![Component diagram (run time)](../diagrams/out/component.png)

The component diagram shows the parts that run when the system answers requests. Each arrow
is an import or a call in the code.

- **Clients.** The app page (`frontend/web`) uses both interfaces of the server. The fallback
  Streamlit dashboard (`frontend/fallback`) uses the Ask API only.
- **Ask API** (`orchestrator/app.py`, `http_guards.py`, `stream.py`, `startup.py`) offers
  `POST /ask`, `POST /ask/stream` and `GET /health`. It runs the supervisor graph and opens the
  checkpoint database.
- **Dashboard API** (`orchestrator/dashboard/routes.py`, `shapes.py`) offers
  `GET /api/dashboard/*` and `GET /app`. It reads the named queries, the anomaly engine's time
  windows and the knowledge-graph files.
- **Supervisor graph** (`graph.py`, `nodes.py`, `routing.py`, `safety.py`, `guard_out.py`)
  calls the four engines and the LLM client.
- **Engines.** Retrieval uses Qdrant. Named queries and anomaly scores use PostgreSQL. The
  knowledge graph reads `data/kg` and borrows the retrieval embedder. The LLM client is the only
  server component that calls a service outside the machine (HTTPS); in the browser, the app page
  also loads its fonts from Google Fonts.
- **SQL guard.** It is a component with no incoming arrow, because no run-time component
  imports it.
- The explorer page (`frontend/explorer`) is not drawn. It is a static file with recorded
  answers and uses no component.

## UML Deployment diagram

![Deployment diagram: one machine, services on 127.0.0.1](../diagrams/out/deployment.png)

The live system runs on one machine. Every service listens on 127.0.0.1 only. Outside this diagram,
GitHub Pages serves a static copy of the explorer and of the app page with its recorded snapshot
(<https://afel6.github.io/SovereignFin-3M/>, pull request #17, 2 December 2026). No server of the
project runs behind it; both pages load their fonts from Google Fonts, and the app page's
`GET /health` gets a 404 there.

- **Browser.** It shows the app page from `http://127.0.0.1:8000/app`, or the explorer opened
  from disk.
- **Python 3.13** (installed by uv; `pyproject.toml` requires 3.13) runs two processes. uvicorn
  serves `orchestrator.app:app` on 127.0.0.1:8000 (`orchestrator/__main__.py:11`). Streamlit
  serves the fallback dashboard on 127.0.0.1:8501 (`.streamlit/config.toml`). The API process
  also uses three local folders in `data/`: it writes the checkpoint database and reads the
  knowledge-graph files and the embedding models.
- **Docker Engine** runs two containers from `docker-compose.yml`: `postgres:16.16` on
  127.0.0.1:5432 with the volume `pgdata`, and `qdrant/qdrant:v1.20.2` on 127.0.0.1:6333 with
  the volume `qdrant_storage`.
- **LLM provider (ACT-5).** The NVIDIA build API at `https://integrate.api.nvidia.com/v1`
  (`orchestrator/llm.py:34`) is the only node outside the machine in this diagram. The default fast
  model, which writes the plan, is `nvidia/nemotron-3.5-bolt-e4b`. The default strong model, which
  writes the answer, is `nvidia/nemotron-3-ultra-550b-a55b` (`orchestrator/llm.py:38` to `:41`). The
  variables `SF_LLM_FAST_MODEL` and `SF_LLM_STRONG_MODEL` can replace them. Only the question and
  the evidence chosen for it are sent there.

## At least two software design patterns used, with the reason for each

The code uses the four patterns below. Python functions are values, so the code mostly writes
these patterns with functions passed as arguments rather than with class hierarchies.

### Strategy

**Where.** `rag_engine/api.py:184` defines `_search(query, tickers, k, ranked)`, where `ranked`
is the ranking strategy. `search()` passes hybrid ranking (`rag_engine/api.py:199`).
`dense_search()` passes dense-only ranking (`:204`), and `sparse_search()` passes BM25-only
ranking (`:212`). The orchestrator uses the same idea twice. `_retrieve(state, search)`
(`orchestrator/nodes.py:152`) takes the search function, and `_guard(state, check)`
(`orchestrator/nodes.py:328`) takes the answer check. `_steps()` (`orchestrator/graph.py:98`)
chooses the steps when the graph is built: `rag_dense_node` instead of `rag_node`, and
`guard_out_off_node` instead of `guard_out_node`.

**Why.** The evaluation compares the full system with versions that have one part changed:
dense-only retrieval, BM25-only retrieval and the answer guard turned off. With Strategy, every
version runs the same code except for the one swapped step, so a measured difference comes from
that step alone. The service always builds with the defaults: hybrid retrieval and the guard on
(`orchestrator/graph.py:157`).

### Decorator

**Where.** `_timed(name, step)` (`orchestrator/graph.py:124`) wraps a step function. The wrapper
has the same signature as the step. It reports the start of the step, runs it, measures its
time, writes the trace entry and reports the end. `_builder()` puts the wrapper around every
traced step when it adds the step to the graph (`orchestrator/graph.py:144`).

**Why.** Every answer must carry a trace with each step's time and status, and the stream must
send each step as it starts and ends (FR-05). The decorator adds this to all eight traced steps
in one place (the traced steps are listed in `TRACE_STEPS`, `orchestrator/graph.py:43`), so no
step function measures its own time. The step functions only read the state and return their
changes.

### Observer

**Where.** A run can carry a listener, `on_step` (the `StepReport` type,
`orchestrator/graph.py:65`). `_report()` (`orchestrator/graph.py:117`) calls it whenever a step
starts or ends. For `POST /ask/stream`, the subscriber is `StepFeed.on_step`
(`orchestrator/stream.py:88`). It moves each report from the graph's worker thread to the event
loop's queue, and `_run_frames()` turns the queued reports into SSE `step` events
(`orchestrator/stream.py:99`). `POST /ask` passes no listener.

**Why.** The graph runs on worker threads and must not know about HTTP or server-sent events.
With an observer, both routes run the same graph (`orchestrator/app.py:186` to `:190`). Only
the streaming route subscribes to the step reports.

### Facade

**Where.** Each engine has one entry module whose functions are its only public surface
(`docs/contracts.md#2-engine-apis`). `rag_engine/api.py:199` `search()` hides the embedder, the
Qdrant client, the two prefetch branches, reciprocal rank fusion and the ticker filter.
`database/queries.py:215` `run_named()` hides parameter checks, the fixed binds, the connection,
the read-only transaction and the statement timer. `rdl_engine/api.py:36` `top_anomalies()`
hides the score table. `atlas_kv/api.py:93` `lookup()` hides the index files and the vector
search.

**Why.** The orchestrator calls each engine through one function with a contract in
`docs/contracts.md`. An engine can change inside without any change in the orchestrator, and
each engine has its own tests folder (`rag_engine/tests`, `database/tests`, `rdl_engine/tests`,
`atlas_kv/tests`). The engine folders also import no orchestrator module other than the LLM
client and the API models (`docs/contracts.md#llm-client`), so the dependency runs one way. The
component diagram above shows this: the supervisor depends only on these four entry modules.
