# Function Point Analysis (IFPUG)

RET/FTR = record element types for ILF/EIF, file types referenced for EI/EO/EQ.

## Counted functions

| ID | Type | Function | From | RET/FTR | DET | Complexity | UFP |
|---|---|---|---|---|---|---|---|
| ILF-1 | ILF | Cleaned 10-K question/answer dataset | `docs/contracts.md#cleaned-output-schema` | 1 | 13 | Low | 7 |
| ILF-2 | ILF | Passage index (Qdrant collection tenk_passages) | `docs/contracts.md#rag-engine-api`<br>`rag_engine/api.py:294` | 1 | 7 | Low | 7 |
| ILF-3 | ILF | Companies table | `database/init.sql:15` | 1 | 5 | Low | 7 |
| ILF-4 | ILF | Vendors table | `database/init.sql:23` | 1 | 6 | Low | 7 |
| ILF-5 | ILF | Transactions table (supplier invoices and payments) | `database/init.sql:34` | 1 | 9 | Low | 7 |
| ILF-6 | ILF | Anomaly scores table | `database/init.sql:48`<br>`docs/contracts.md#anomaly-scores-table` | 1 | 6 | Low | 7 |
| ILF-7 | ILF | Knowledge-graph triples | `docs/contracts.md#triple-vocabulary`<br>`docs/contracts.md#knowledge-api` | 1 | 8 | Low | 7 |
| ILF-8 | ILF | Conversation threads (answering checkpoints per thread_id) | `orchestrator/startup.py:17`<br>`docs/contracts.md#ask-request` | 1 | 5 | Low | 7 |
| EIF-1 | EIF | Company reference list (`tickers.csv`) | `data_pipeline/reference/tickers.csv`<br>`docs/contracts.md#cleaned-output-schema` | 1 | 4 | Low | 5 |
| EIF-2 | EIF | Evaluation results and `verify.py` claims | `docs/contracts.md#dashboard-shapes` | 2 | 10 | Low | 5 |
| EI-1 | EI | Download and clean the 10-K dataset | `README.md:101`<br>`data_pipeline/contract/build_reference.py`<br>`docs/contracts.md#raw-input` | 2 | 7 | Average | 4 |
| EI-2 | EI | Generate and load the ERP data | `README.md:102`<br>`README.md:108`<br>`data_pipeline/synth/__main__.py`<br>`database/rebuild.py` | 3 | 20 | High | 6 |
| EI-3 | EI | Build the passage index | `rag_engine/api.py:294`<br>`README.md:118` | 2 | 7 | Average | 4 |
| EI-4 | EI | Train the anomaly model and store scores | `rdl_engine/api.py:59`<br>`README.md:109` | 4 | 8 | High | 6 |
| EI-5 | EI | Build the knowledge graph | `atlas_kv/build.py:327`<br>`README.md:119` | 6 | 10 | High | 6 |
| EO-1 | EO | Answer a question with citations and a chart (POST /ask, also sent as events by POST /ask/stream) | `docs/contracts.md#ask-request`<br>`docs/contracts.md#ask-response`<br>`docs/contracts.md#ask-trace`<br>`docs/contracts.md#chart-spec`<br>`docs/contracts.md#ask-stream` | 9 | 21 | High | 7 |
| EO-2 | EO | Dashboard summary totals | `docs/contracts.md#dashboard-shapes`<br>`database/queries/dash_summary.sql` | 3 | 13 | Average | 5 |
| EO-3 | EO | Red-flags panel (heatmap, top flags, reasons, windows, exhibit) | `docs/contracts.md#dashboard-shapes`<br>`database/queries/dash_top_flags.sql`<br>`database/queries/dash_exhibit.sql` | 4 | 30 | High | 7 |
| EO-4 | EO | Spend and payment panel (sector spend, top vendors, late rate, days to pay) | `docs/contracts.md#dashboard-shapes`<br>`database/queries/dash_late_rate.sql` | 3 | 18 | Average | 5 |
| EO-5 | EO | Company detail | `docs/contracts.md#dashboard-api`<br>`database/queries/dash_company.sql` | 5 | 25 | High | 7 |
| EO-6 | EO | Health status (ok or degraded) | `docs/contracts.md#health-endpoint`<br>`orchestrator/app.py:247` | 0 | 4 | Low | 4 |
| EQ-1 | EQ | Evaluation results panel | `docs/contracts.md#dashboard-shapes` | 1 | 10 | Low | 3 |
| EQ-2 | EQ | Knowledge-graph panel (nodes and edges) | `docs/contracts.md#dashboard-shapes` | 1 | 8 | Low | 3 |

## Unadjusted function points

| Type | Low | Average | High | Count × weight |
|---|---|---|---|---|
| ILF | 8 | 0 | 0 | 8 × 7 + 0 × 10 + 0 × 15 = 56 |
| EIF | 2 | 0 | 0 | 2 × 5 + 0 × 7 + 0 × 10 = 10 |
| EI | 0 | 2 | 3 | 0 × 3 + 2 × 4 + 3 × 6 = 26 |
| EO | 1 | 2 | 3 | 1 × 4 + 2 × 5 + 3 × 7 = 35 |
| EQ | 2 | 0 | 0 | 2 × 3 + 0 × 4 + 0 × 6 = 6 |

UFP = 56 + 10 + 26 + 35 + 6 = 133

## General system characteristics (0 to 5)

| ID | Characteristic | Rating | Reason |
|---|---|---|---|
| GSC-1 | Data communications | 3 | online over HTTP only (JSON replies and server-sent events); the hosted LLM is called over HTTPS |
| GSC-2 | Distributed data processing | 3 | the API, PostgreSQL, Qdrant and the hosted LLM are separate components that exchange data online |
| GSC-3 | Performance | 3 | answers must arrive within the 90 s cap and the team measured p95 latency, but no special CPU design was needed |
| GSC-4 | Heavily used configuration | 1 | one local PC; the only restriction is the loopback binding of every service |
| GSC-5 | Transaction rate | 1 | a small analyst team asks questions; no peak-load design |
| GSC-6 | Online data entry | 5 | every user transaction (question, dashboard view) is interactive |
| GSC-7 | End-user efficiency | 4 | charts, citations, a trace of the steps, a dashboard, keyboard use and recorded mode; a dedicated UI design was made |
| GSC-8 | Online update | 1 | only the conversation threads are updated online; the data files are rebuilt offline |
| GSC-9 | Complex processing | 5 | security checks (SQL guard, safety screen, answer guard), heavy logic (routing), math (anomaly model, embeddings), many exception replies, several inputs and outputs per answer |
| GSC-10 | Reusability | 3 | each engine exposes one documented `api.py` that contributor implementations reuse |
| GSC-11 | Installation ease | 3 | the install and run steps are written for graders and were tested from a fresh clone |
| GSC-12 | Operational ease | 2 | startup checks and a one-command rebuild are provided; an operator still starts the services |
| GSC-13 | Multiple sites | 2 | built and tested for Windows and Linux on similar hardware (CI matrix) |
| GSC-14 | Facilitate change | 3 | free-text questions act as a complex query facility; control data stays in env variables and files |

TDI = 3 + 3 + 3 + 1 + 1 + 5 + 4 + 1 + 5 + 3 + 3 + 2 + 2 + 3 = 39

VAF = 0.65 + 0.01 × 39 = 1.04

AFP = UFP × VAF = 133 × 1.04 = 138.32

## Considered and not counted

| Item | Reason |
|---|---|
| POST /ask/stream | the same elementary process as EO-1: same input, same logic, same answer fields; only the delivery differs |
| Mock server (`orchestrator/mock_server.py`) | a development stand-in with canned replies, not a user function |
| Fallback UI, explorer page and app page screens | other screens over the routes counted above; one function reached through several screens is counted once |
| GET /app | delivers a built page from disk; it reads no logical file |
| Anomaly model files and embedding models in `data/models/` | implementation files; the user-visible model_version is a DET of ILF-6 |
| Raw 10-K download file | the input of EI-1, not a logical file the application keeps |
