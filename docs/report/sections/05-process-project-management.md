# 5.5 Software Process Model and Project Management

This section names the process the team followed and plans and measures the project. Every effort,
schedule and probability figure below is copied by script from the calculation outputs in
`docs/report/calc/out/` (`fpa.md`, `cocomo.md`, `schedule.md` and the three charts). One command writes those
files from the inputs in `docs/report/calc/inputs/`, where every assumption names its source or is marked as a
team estimate: `uv run --no-sync python -m docs.report.calc.build`.

## Chosen SDLC / process model and the reason it was chosen

### The model: incremental delivery in vertical slices on fixed contracts

The team used an **incremental process model** [27]. A short plan-driven start fixed the
architecture and the interfaces between the parts. The system was then built in increments, and each increment
was a vertical slice: a working part of the system, from its data to its API, with its own tests, finished and
checked against its acceptance criteria before later work built on it.

The real history, taken from the git log and copied from the schedule (activities that are done carry their git
log dates):

<!-- copied from ../calc/out/schedule.md, block "Forward and backward pass", rows with status done; copy again after a calc rebuild -->

| ID | WBS | Activity | Start | Finish |
|---|---|---|---|---|
| A | 1.1.1 | Repository, CI gate, foundation and contracts | 2026-11-24 | 2026-11-24 |
| B | 1.2.1 | 10-K download, cleaning and validator; synthetic ERP database | 2026-11-24 | 2026-11-25 |
| C | 1.3.1 | Retrieval engine | 2026-11-25 | 2026-11-26 |
| D | 1.3.2 | Anomaly engine | 2026-11-25 | 2026-11-26 |
| E | 1.3.3 | Orchestrator and /ask API | 2026-11-25 | 2026-11-26 |
| F | 1.3.4 | Knowledge graph | 2026-11-25 | 2026-11-26 |
| G | 1.4.1 | Fallback UI, explorer page and core benchmark | 2026-11-25 | 2026-11-26 |
| H | 1.5.1 | Evaluation re-runs, knowledge-graph and benchmark results, verify.py claims | 2026-11-28 | 2026-11-30 |
| I | 1.4.2 | Dashboard queries and API, app UI, answer stream | 2026-11-28 | 2026-11-29 |
| J | 1.5.2 | Contributor merges, startup checks, README and slides | 2026-11-30 | 2026-11-30 |
| M1 | 1.5.3 | Milestone: system complete | 2026-11-30 | 2026-11-30 |

<!-- end of copied block -->

How the increments ran:

1. **Plan-driven start (activity A).** On the first day the team fixed the
   public contracts in `docs/contracts.md` (data schemas, Python signatures, the HTTP API, SQL tables and
   environment variables), wrote one task brief per contributor module in `docs/tasks/` (M2 to M8), and set up
   the CI gate. Engine APIs were first written as stubs, so other parts could be built and tested against them.
2. **Parallel increments (activities B to G).** The data layer, the retrieval engine, the anomaly engine, the
   orchestrator with the `/ask` API, the knowledge graph and the first user interfaces were built at the same
   time against the fixed contracts. Commit scopes such as `s0`, `s3`, `s4`, `s5` and `s6` in the git log name
   the slices.
3. **Integration increments (activities H, I, J).** Evaluation re-runs, the benchmark and `verify.py`; the
   dashboard, the app UI and the answer stream, which were added as a new increment on 28 and 29 November; and the
   contributor modules, merged through pull requests #4, #5, #6, #11 and #12 on 30 November (merge commits
   2053e4e, aa24b9e, 1186c67, 6f16549 and e174bfd). Milestone M1, "system complete", closed the software part,
   except five parts merged later: the M6 Streamlit dashboard (pull request #14 on 1 December and #16 on
   2 December) and, on 2 December, the static GitHub Pages copy of the recorded pages (#17), the M8 benchmark
   against plain RAG (#18, #19 and #20, its small-model run #22, and on 7 December the num-12 wording fix #29),
   the M5 live sample (#21, replaced by #23) and the M7 safety suite (#24, #25 and #26). The maintainer (afel6)
   made #17 to #22 and #24 to #26 with Claude Code; the M7 and M8 contributors did not build M7 and M8, but seven
   M7 cases contain test inputs pushed by the M7 contributor on 26 November. The M5 contributor made #23 with a
   coding agent, and the M8 contributor #29 with Claude Code, as #23 and #29 state (5.14).
4. **Report increments (activities K to U).** The calculations, diagrams, analysis models, this report, the
   slides, the video and the submission follow the same pattern: each output is built from checked inputs and
   checked before the next step uses it.

Tests first is the project rule (`AGENTS.md`); in pull requests #5, #14 and #16 the contributor's feature commit
comes before the test commit. Practices kept in every increment: `scripts/gate.py` runs the same checks
as CI (lock file, `ruff check`, `ruff format --check`, pytest with coverage); contributors work on their own
`mN/*` branches and a path guard in CI rejects a pull request that touches files outside their brief. The team
wrote code, tests and documents with AI coding agents under these rules (see 5.14).

Commits per day, from `git log --format=%ad --date=short 71461e6 | sort | uniq -c` (265 commits in total,
`git rev-list --count 71461e6`):

| Date | 24 Nov | 25 Nov | 26 Nov | 27 Nov | 28 Nov | 29 Nov | 30 Nov |
|---|---|---|---|---|---|---|---|
| Commits | 22 | 59 | 46 | 0 | 11 | 72 | 55 |

The day without commits, 2026-11-27, is a non-working day in the PERT calendar below.

### Why this model was chosen

1. **A short, fixed deadline.** The project had 13 calendar days. In an incremental model each
   finished slice leaves a system that runs, so the working application the brief demands existed early (milestone
   M1) and was never at risk from late report work.
2. **Parallel work by a team of eight with AI coding agents.** Only the interfaces were planned up front. Once the
   contracts were fixed, five engine and interface activities (C to G) ran in parallel, which the PERT network
   below shows.
3. **Risk early.** The uncertain parts sat in early slices with their own acceptance checks: the free hosted LLM
   (its first default model ids returned HTTP 410, `cocomo.md`, driver VIRT), the choice between a graph neural
   network and gradient-boosted trees for the anomaly scores (decided by a measured comparison), and the GPU needs
   of AtlasKV (5.4, DR-04).
4. **A stable core with growing edges.** The core requirements were known on day 1, but the dashboard, the app UI
   and the answer stream came later. An incremental model takes such needs as a new increment (activity I)
   instead of reopening finished work.

### Models considered and not chosen

- **Waterfall:** one pass from requirements to testing, with no running system until the end. A late discovery,
  such as the changed LLM model ids, would have surfaced in the final days, and the added dashboard would have
  meant going back a phase.
- **Scrum:** a sprint cycle with its planning, review and retrospective events is built for a steady team over
  several weeks; in 13 calendar days these events would take a large share of the time.
- **Spiral:** cycles of formal risk analysis and prototypes suit large, high-risk projects; for this scope the
  acceptance check at the end of each slice covered the risks at a much lower cost.

## Work Breakdown Structure (WBS)

The work breakdown structure is deliverable-oriented. Groups 1.1 to 1.5 build and evaluate the software; groups
1.6 and 1.7 produce the report, the presentation, the video and the submission, the other deliverables of the
brief. Each work package carries the letter of its activity in the PERT network.

![Work breakdown structure](../calc/out/wbs.png)

<!-- copied from ../calc/out/schedule.md, block "Work breakdown structure"; copy again after a calc rebuild -->

| WBS | Element | Activity |
|---|---|---|
| 1 | SovereignFin-3M term project | - |
| 1.1 | Initiation and planning | - |
| 1.1.1 | Repository, CI gate, foundation and contracts | A |
| 1.2 | Data layer | - |
| 1.2.1 | 10-K download, cleaning and validator; synthetic ERP database | B |
| 1.3 | Engines and answering API | - |
| 1.3.1 | Retrieval engine | C |
| 1.3.2 | Anomaly engine | D |
| 1.3.3 | Orchestrator and /ask API | E |
| 1.3.4 | Knowledge graph | F |
| 1.4 | User interfaces and dashboard | - |
| 1.4.1 | Fallback UI, explorer page and core benchmark | G |
| 1.4.2 | Dashboard queries and API, app UI, answer stream | I |
| 1.5 | Evaluation and release | - |
| 1.5.1 | Evaluation re-runs, knowledge-graph and benchmark results, verify.py claims | H |
| 1.5.2 | Contributor merges, startup checks, README and slides | J |
| 1.5.3 | Milestone: system complete | M1 |
| 1.6 | Report and analysis models | - |
| 1.6.1 | Estimation and value calculations | K |
| 1.6.2 | Requirements catalogue and sections 5.2, 5.4, 5.6 | M |
| 1.6.3 | Literature review and reference check | N |
| 1.6.4 | Design diagrams (UML, DFD, fishbone) | L |
| 1.6.5 | Use-case and activity diagrams | O |
| 1.6.6 | Report sections 5.1, 5.5, 5.7 to 5.14 and slides | P |
| 1.6.7 | PDF build and slides export | R |
| 1.7 | Presentation, final check and submission | - |
| 1.7.1 | Screenshots of the live app and the video | Q |
| 1.7.2 | Final check against the brief and corrections | S |
| 1.7.3 | Names, contribution matrix approval and final PDF | T |
| 1.7.4 | Individual submission by every member | U |

<!-- end of copied block -->

## Effort estimation: Function Point Analysis and COCOMO, with every calculation step shown

### Function Point Analysis

Function Point Analysis [28] measures the size of the system from what it does for its
users, not from its code. The count follows the IFPUG rules: data functions (internal logical files, ILF, and
external interface files, EIF) and transactional functions (external inputs, EI, external outputs, EO, and
external inquiries, EQ) are listed and rated Low, Average or High by their record element types or file types
referenced and their data element types (DET). The weights give the unadjusted function points (UFP). Fourteen
general system characteristics, each rated 0 to 5, give the total degree of influence (TDI), the value
adjustment factor (VAF = 0.65 + 0.01 × TDI) and the adjusted function points (AFP = UFP × VAF). Every counted
function cites the contract section or file that defines it.

#### Step 1: identify and rate the functions

<!-- copied from ../calc/out/fpa.md, block introduction; copy again after a calc rebuild -->

RET/FTR = record element types for ILF/EIF, file types referenced for EI/EO/EQ.

<!-- end of copied block -->

<!-- copied from ../calc/out/fpa.md, block "Counted functions"; copy again after a calc rebuild -->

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
| EI-1 | EI | Download and clean the 10-K dataset | `README.md:103`<br>`data_pipeline/contract/build_reference.py`<br>`docs/contracts.md#raw-input` | 2 | 7 | Average | 4 |
| EI-2 | EI | Generate and load the ERP data | `README.md:104`<br>`README.md:110`<br>`data_pipeline/synth/__main__.py`<br>`database/rebuild.py` | 3 | 20 | High | 6 |
| EI-3 | EI | Build the passage index | `rag_engine/api.py:294`<br>`README.md:120` | 2 | 7 | Average | 4 |
| EI-4 | EI | Train the anomaly model and store scores | `rdl_engine/api.py:59`<br>`README.md:111` | 4 | 8 | High | 6 |
| EI-5 | EI | Build the knowledge graph | `atlas_kv/build.py:327`<br>`README.md:121` | 6 | 10 | High | 6 |
| EO-1 | EO | Answer a question with citations and a chart (POST /ask, also sent as events by POST /ask/stream) | `docs/contracts.md#ask-request`<br>`docs/contracts.md#ask-response`<br>`docs/contracts.md#ask-trace`<br>`docs/contracts.md#chart-spec`<br>`docs/contracts.md#ask-stream` | 9 | 21 | High | 7 |
| EO-2 | EO | Dashboard summary totals | `docs/contracts.md#dashboard-shapes`<br>`database/queries/dash_summary.sql` | 3 | 13 | Average | 5 |
| EO-3 | EO | Red-flags panel (heatmap, top flags, reasons, windows, exhibit) | `docs/contracts.md#dashboard-shapes`<br>`database/queries/dash_top_flags.sql`<br>`database/queries/dash_exhibit.sql` | 4 | 30 | High | 7 |
| EO-4 | EO | Spend and payment panel (sector spend, top vendors, late rate, days to pay) | `docs/contracts.md#dashboard-shapes`<br>`database/queries/dash_late_rate.sql` | 3 | 18 | Average | 5 |
| EO-5 | EO | Company detail | `docs/contracts.md#dashboard-api`<br>`database/queries/dash_company.sql` | 5 | 25 | High | 7 |
| EO-6 | EO | Health status (ok or degraded) | `docs/contracts.md#health-endpoint`<br>`orchestrator/app.py:247` | 0 | 4 | Low | 4 |
| EQ-1 | EQ | Evaluation results panel | `docs/contracts.md#dashboard-shapes` | 1 | 10 | Low | 3 |
| EQ-2 | EQ | Knowledge-graph panel (nodes and edges) | `docs/contracts.md#dashboard-shapes` | 1 | 8 | Low | 3 |

<!-- end of copied block -->

#### Step 2: unadjusted function points

<!-- copied from ../calc/out/fpa.md, block "Unadjusted function points"; copy again after a calc rebuild -->

| Type | Low | Average | High | Count × weight |
|---|---|---|---|---|
| ILF | 8 | 0 | 0 | 8 × 7 + 0 × 10 + 0 × 15 = 56 |
| EIF | 2 | 0 | 0 | 2 × 5 + 0 × 7 + 0 × 10 = 10 |
| EI | 0 | 2 | 3 | 0 × 3 + 2 × 4 + 3 × 6 = 26 |
| EO | 1 | 2 | 3 | 1 × 4 + 2 × 5 + 3 × 7 = 35 |
| EQ | 2 | 0 | 0 | 2 × 3 + 0 × 4 + 0 × 6 = 6 |

UFP = 56 + 10 + 26 + 35 + 6 = 133

<!-- end of copied block -->

#### Step 3: general system characteristics, VAF and AFP

<!-- copied from ../calc/out/fpa.md, block "General system characteristics (0 to 5)"; copy again after a calc rebuild -->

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

<!-- end of copied block -->

#### Items considered and not counted

<!-- copied from ../calc/out/fpa.md, block "Considered and not counted"; copy again after a calc rebuild -->

| Item | Reason |
|---|---|
| POST /ask/stream | the same elementary process as EO-1: same input, same logic, same answer fields; only the delivery differs |
| Mock server (`orchestrator/mock_server.py`) | a development stand-in with canned replies, not a user function |
| Fallback UI, explorer page and app page screens | other screens over the routes counted above; one function reached through several screens is counted once |
| GET /app | delivers a built page from disk; it reads no logical file |
| Anomaly model files and embedding models in `data/models/` | implementation files; the user-visible model_version is a DET of ILF-6 |
| Raw 10-K download file | the input of EI-1, not a logical file the application keeps |

<!-- end of copied block -->

The system's size is therefore 138.32 adjusted function points.

### COCOMO

COCOMO 81 [29] estimates effort from size. The basic model uses size alone; the intermediate model
multiplies the nominal effort by an effort adjustment factor (EAF), the product of 15 cost-driver multipliers.
Size is taken two ways: (a) from the function points, at 24 source lines of code per function
point, the Perl row of the QSM function point languages table, which has no Python row and says to use a
comparable language [30]; and (b) from the measured code.

#### Mode and formulas

<!-- copied from ../calc/out/cocomo.md, block introduction; copy again after a calc rebuild -->

Mode: semi-detached. team estimate: the team knew Python but not financial question answering, retrieval, LLM orchestration or anomaly models, and the interfaces were fixed in advance by docs/contracts.md under a hard deadline; that mix sits between organic (familiar work, flexible requirements) and embedded (tight hardware or regulatory coupling)

Formulas: E = a × KLOC^b (person-months), TDEV = c × E^d (months), staff = E / TDEV.

<!-- end of copied block -->

#### Step 1: size

<!-- copied from ../calc/out/cocomo.md, block "Size"; copy again after a calc rebuild -->

KLOC (a) = AFP × SLOC per FP / 1000 = 138.32 × 24 / 1000 = 3.320

KLOC (b) = measured SLOC / 1000 = 9.674. 9674 SLOC in 98 files at commit 96bede0 (measured: uv run --no-sync python -m docs.report.calc.sloc --commit 96bede0); not counted: evaluation/ (benchmark harness), verify.py, verify_rules.py, scripts/, docs/, every tests/ folder, test_*.py, conftest.py, and the JavaScript of frontend/web.

<!-- end of copied block -->

#### Step 2: basic COCOMO

<!-- copied from ../calc/out/cocomo.md, block "Basic COCOMO"; copy again after a calc rebuild -->

##### Basic COCOMO, size a: AFP × SLOC per FP (KLOC = 3.320)

E = a × KLOC^b = 3.0 × 3.320^1.12 = 11.50 person-months

TDEV = c × E^d = 2.5 × 11.50^0.35 = 5.88 months

Staff = E / TDEV = 11.50 / 5.88 = 1.96 people

##### Basic COCOMO, size b: measured SLOC (KLOC = 9.674)

E = a × KLOC^b = 3.0 × 9.674^1.12 = 38.11 person-months

TDEV = c × E^d = 2.5 × 38.11^0.35 = 8.94 months

Staff = E / TDEV = 38.11 / 8.94 = 4.26 people

<!-- end of copied block -->

#### Step 3: intermediate COCOMO

<!-- copied from ../calc/out/cocomo.md, block "Intermediate COCOMO cost drivers"; copy again after a calc rebuild -->

| Driver | Name | Rating | Multiplier | Reason |
|---|---|---|---|---|
| RELY | Required software reliability | High | 1.15 | wrong figures in a financial answer cost money, but no life or safety risk |
| DATA | Database size | Very High | 1.16 | data/ holds 88 MB on disk (du -sh data); without the 65 MB of embedding models in data/models about 23 MB of data remain, against fewer than 10,000 SLOC, which is still above 1,000 bytes per SLOC |
| CPLX | Product complexity | High | 1.15 | routing, retrieval ranking, numeric grounding checks and a learned anomaly model |
| TIME | Execution time constraint | Nominal | 1.00 | a 90 s cap per answer on an ordinary PC; no tight CPU budget |
| STOR | Main storage constraint | Nominal | 1.00 | runs in the memory of one desktop PC |
| VIRT | Virtual machine volatility | Nominal | 1.00 | pinned Python packages, but the hosted LLM ids changed during the project (the first default ids returned HTTP 410) |
| TURN | Computer turnaround time | Low | 0.87 | interactive development with tests in minutes |
| ACAP | Analyst capability | Nominal | 1.00 | team estimate: undergraduate analysts with course training |
| AEXP | Applications experience | Low | 1.13 | the team's first financial question-answering system |
| PCAP | Programmer capability | Nominal | 1.00 | team estimate: undergraduate programmers |
| VEXP | Virtual machine experience | Low | 1.10 | Docker, PostgreSQL roles, Qdrant and LangGraph were new to most members |
| LEXP | Programming language experience | Nominal | 1.00 | Python was familiar |
| MODP | Modern programming practices | High | 0.91 | a tests-first rule, a CI gate, written contracts and pull-request checks |
| TOOL | Use of software tools | Very High | 0.83 | AI coding agents, CI, lint, format and coverage gates |
| SCED | Required development schedule | Very Low | 1.23 | 13 calendar days against a nominal schedule of months: below 75 % of nominal, the table's lowest band |

EAF = 1.15 × 1.16 × 1.15 × 1.00 × 1.00 × 1.00 × 0.87 × 1.00 × 1.13 × 1.00 × 1.10 × 1.00 × 0.91 × 0.83 × 1.23 = 1.5412

##### Intermediate COCOMO, size a: AFP × SLOC per FP

Nominal E = a × KLOC^b = 3.0 × 3.320^1.12 = 11.50 PM

E = nominal × EAF = 11.50 × 1.5412 = 17.73 person-months

TDEV = 2.5 × 17.73^0.35 = 6.84 months; staff = 17.73 / 6.84 = 2.59 people

##### Intermediate COCOMO, size b: measured SLOC

Nominal E = a × KLOC^b = 3.0 × 9.674^1.12 = 38.11 PM

E = nominal × EAF = 38.11 × 1.5412 = 58.73 person-months

TDEV = 2.5 × 58.73^0.35 = 10.40 months; staff = 58.73 / 10.40 = 5.65 people

<!-- end of copied block -->

#### Reading the estimate

<!-- copied from ../calc/out/cocomo.md, block "Reading"; copy again after a calc rebuild -->

COCOMO 81 models a conventional team without AI coding tools. The real schedule (schedule.md) is far shorter because the team worked in parallel with AI coding agents; the estimate is the effort such a team would need, and it prices the development cost in value.md.

<!-- end of copied block -->

COCOMO 81 models a conventional team that works without AI tools: on the function-point size it needs
17.73 person-months over 6.84 months. The real project ran for 13 calendar days
because the team built the parts in parallel with AI coding agents (activities A to J below). The two figures
answer different questions: COCOMO gives the effort a conventional team would need, and 5.11 prices the
development cost from it; the PERT network and the Gantt chart below describe the schedule this team really
kept. The measured code (9.674 KLOC) is larger than the size from function points (3.320 KLOC)
because it also holds input checks, error handling and data validation; 5.11 shows the cost on that size as a
stress case.

## PERT chart, Gantt chart and critical path analysis

### Calendar and three-point estimates

PERT [31] gives each activity an optimistic (o), most likely (m) and pessimistic (p)
duration and works with the expected time and its variance. Activities that are done have their real git log
dates, so o = m = p and their variance is 0; the planned activities carry team estimates.

<!-- copied from ../calc/out/schedule.md, block introduction; copy again after a calc rebuild -->

Durations are in working days. Day 0 starts at 00:00 on 2026-11-24; 2026-11-27 had no recorded work and is not a working day. The deadline is the end of 2026-12-06, working day 12. Work up to working day 6 is done; its durations are the actual git log dates, so o = m = p and the variance is 0.

<!-- end of copied block -->

<!-- copied from ../calc/out/schedule.md, block "Expected time and variance"; copy again after a calc rebuild -->

te = (o + 4m + p) / 6 and variance = ((p − o) / 6)².

| ID | te | Variance |
|---|---|---|
| A | (1 + 4 × 1 + 1) / 6 = 1.000 | ((1 − 1) / 6)² = 0.0000 |
| B | (2 + 4 × 2 + 2) / 6 = 2.000 | ((2 − 2) / 6)² = 0.0000 |
| C | (2 + 4 × 2 + 2) / 6 = 2.000 | ((2 − 2) / 6)² = 0.0000 |
| D | (2 + 4 × 2 + 2) / 6 = 2.000 | ((2 − 2) / 6)² = 0.0000 |
| E | (2 + 4 × 2 + 2) / 6 = 2.000 | ((2 − 2) / 6)² = 0.0000 |
| F | (2 + 4 × 2 + 2) / 6 = 2.000 | ((2 − 2) / 6)² = 0.0000 |
| G | (2 + 4 × 2 + 2) / 6 = 2.000 | ((2 − 2) / 6)² = 0.0000 |
| H | (3 + 4 × 3 + 3) / 6 = 3.000 | ((3 − 3) / 6)² = 0.0000 |
| I | (2 + 4 × 2 + 2) / 6 = 2.000 | ((2 − 2) / 6)² = 0.0000 |
| J | (1 + 4 × 1 + 1) / 6 = 1.000 | ((1 − 1) / 6)² = 0.0000 |
| M1 | (0 + 4 × 0 + 0) / 6 = 0.000 | ((0 − 0) / 6)² = 0.0000 |
| K | (1 + 4 × 1.5 + 2) / 6 = 1.500 | ((2 − 1) / 6)² = 0.0278 |
| L | (1 + 4 × 1.5 + 2) / 6 = 1.500 | ((2 − 1) / 6)² = 0.0278 |
| M | (0.5 + 4 × 1 + 1.5) / 6 = 1.000 | ((1.5 − 0.5) / 6)² = 0.0278 |
| N | (1 + 4 × 1.5 + 2.5) / 6 = 1.583 | ((2.5 − 1) / 6)² = 0.0625 |
| O | (0.25 + 4 × 0.5 + 1) / 6 = 0.542 | ((1 − 0.25) / 6)² = 0.0156 |
| P | (1 + 4 × 1.5 + 2) / 6 = 1.500 | ((2 − 1) / 6)² = 0.0278 |
| Q | (0.5 + 4 × 1 + 2) / 6 = 1.083 | ((2 − 0.5) / 6)² = 0.0625 |
| R | (0.25 + 4 × 0.5 + 1) / 6 = 0.542 | ((1 − 0.25) / 6)² = 0.0156 |
| S | (0.5 + 4 × 1 + 1.5) / 6 = 1.000 | ((1.5 − 0.5) / 6)² = 0.0278 |
| T | (0.25 + 4 × 0.5 + 1) / 6 = 0.542 | ((1 − 0.25) / 6)² = 0.0156 |
| U | (0.1 + 4 × 0.25 + 0.5) / 6 = 0.267 | ((0.5 − 0.1) / 6)² = 0.0044 |

<!-- end of copied block -->

### PERT chart

The network is drawn activity on node. Each box shows the expected time (te), the earliest and latest start and
finish (ES, EF, LS, LF) and the slack. The thick red path is the critical path used for the variance; a thin red
border marks the other activities with zero slack. The network is drawn in two rows: the second row continues
after M1, and the links from M1 run along the gap between the rows.

![PERT network with the critical path in red](../calc/out/pert.png)

The forward pass gives ES and EF, the backward pass LS and LF:

<!-- copied from ../calc/out/schedule.md, block "Forward and backward pass"; copy again after a calc rebuild -->

ES = largest EF of the predecessors (0 without any); EF = ES + te; LF = smallest LS of the successors (the project end without any); LS = LF − te; slack = LS − ES.

| ID | WBS | Activity | Pred. | o | m | p | te | Var | ES | EF | LS | LF | Slack | Start | Finish | Status |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A | 1.1.1 | Repository, CI gate, foundation and contracts | - | 1 | 1 | 1 | 1.000 | 0.0000 | 0.000 | 1.000 | 0.000 | 1.000 | 0.000 | 2026-11-24 | 2026-11-24 | done |
| B | 1.2.1 | 10-K download, cleaning and validator; synthetic ERP database | - | 2 | 2 | 2 | 2.000 | 0.0000 | 0.000 | 2.000 | 1.000 | 3.000 | 1.000 | 2026-11-24 | 2026-11-25 | done |
| C | 1.3.1 | Retrieval engine | A | 2 | 2 | 2 | 2.000 | 0.0000 | 1.000 | 3.000 | 1.000 | 3.000 | 0.000 | 2026-11-25 | 2026-11-26 | done |
| D | 1.3.2 | Anomaly engine | A | 2 | 2 | 2 | 2.000 | 0.0000 | 1.000 | 3.000 | 1.000 | 3.000 | 0.000 | 2026-11-25 | 2026-11-26 | done |
| E | 1.3.3 | Orchestrator and /ask API | A | 2 | 2 | 2 | 2.000 | 0.0000 | 1.000 | 3.000 | 1.000 | 3.000 | 0.000 | 2026-11-25 | 2026-11-26 | done |
| F | 1.3.4 | Knowledge graph | A | 2 | 2 | 2 | 2.000 | 0.0000 | 1.000 | 3.000 | 1.000 | 3.000 | 0.000 | 2026-11-25 | 2026-11-26 | done |
| G | 1.4.1 | Fallback UI, explorer page and core benchmark | A | 2 | 2 | 2 | 2.000 | 0.0000 | 1.000 | 3.000 | 1.000 | 3.000 | 0.000 | 2026-11-25 | 2026-11-26 | done |
| H | 1.5.1 | Evaluation re-runs, knowledge-graph and benchmark results, verify.py claims | C, D, E, F, G | 3 | 3 | 3 | 3.000 | 0.0000 | 3.000 | 6.000 | 3.000 | 6.000 | 0.000 | 2026-11-28 | 2026-11-30 | done |
| I | 1.4.2 | Dashboard queries and API, app UI, answer stream | B, E | 2 | 2 | 2 | 2.000 | 0.0000 | 3.000 | 5.000 | 3.000 | 5.000 | 0.000 | 2026-11-28 | 2026-11-29 | done |
| J | 1.5.2 | Contributor merges, startup checks, README and slides | I | 1 | 1 | 1 | 1.000 | 0.0000 | 5.000 | 6.000 | 5.000 | 6.000 | 0.000 | 2026-11-30 | 2026-11-30 | done |
| M1 | 1.5.3 | Milestone: system complete | H, J | 0 | 0 | 0 | 0.000 | 0.0000 | 6.000 | 6.000 | 6.000 | 6.000 | 0.000 | 2026-11-30 | 2026-11-30 | done |
| K | 1.6.1 | Estimation and value calculations | M1 | 1 | 1.5 | 2 | 1.500 | 0.0278 | 6.000 | 7.500 | 6.083 | 7.583 | 0.083 | 2026-12-01 | 2026-12-02 | planned |
| L | 1.6.4 | Design diagrams (UML, DFD, fishbone) | M1 | 1 | 1.5 | 2 | 1.500 | 0.0278 | 6.000 | 7.500 | 6.083 | 7.583 | 0.083 | 2026-12-01 | 2026-12-02 | planned |
| M | 1.6.2 | Requirements catalogue and sections 5.2, 5.4, 5.6 | M1 | 0.5 | 1 | 1.5 | 1.000 | 0.0278 | 6.000 | 7.000 | 6.042 | 7.042 | 0.042 | 2026-12-01 | 2026-12-01 | planned |
| N | 1.6.3 | Literature review and reference check | M1 | 1 | 1.5 | 2.5 | 1.583 | 0.0625 | 6.000 | 7.583 | 6.000 | 7.583 | 0.000 | 2026-12-01 | 2026-12-02 | planned |
| O | 1.6.5 | Use-case and activity diagrams | M | 0.25 | 0.5 | 1 | 0.542 | 0.0156 | 7.000 | 7.542 | 7.042 | 7.583 | 0.042 | 2026-12-02 | 2026-12-02 | planned |
| P | 1.6.6 | Report sections 5.1, 5.5, 5.7 to 5.14 and slides | K, L, N, O | 1 | 1.5 | 2 | 1.500 | 0.0278 | 7.583 | 9.083 | 7.583 | 9.083 | 0.000 | 2026-12-02 | 2026-12-04 | planned |
| Q | 1.7.1 | Screenshots of the live app and the video | K, L | 0.5 | 1 | 2 | 1.083 | 0.0625 | 7.500 | 8.583 | 8.000 | 9.083 | 0.500 | 2026-12-02 | 2026-12-03 | planned |
| R | 1.6.7 | PDF build and slides export | P, Q | 0.25 | 0.5 | 1 | 0.542 | 0.0156 | 9.083 | 9.625 | 9.083 | 9.625 | 0.000 | 2026-12-04 | 2026-12-04 | planned |
| S | 1.7.2 | Final check against the brief and corrections | R | 0.5 | 1 | 1.5 | 1.000 | 0.0278 | 9.625 | 10.625 | 9.625 | 10.625 | 0.000 | 2026-12-04 | 2026-12-05 | planned |
| T | 1.7.3 | Names, contribution matrix approval and final PDF | S | 0.25 | 0.5 | 1 | 0.542 | 0.0156 | 10.625 | 11.167 | 10.625 | 11.167 | 0.000 | 2026-12-05 | 2026-12-06 | planned |
| U | 1.7.4 | Individual submission by every member | T | 0.1 | 0.25 | 0.5 | 0.267 | 0.0044 | 11.167 | 11.433 | 11.167 | 11.433 | 0.000 | 2026-12-06 | 2026-12-06 | planned |

<!-- end of copied block -->

### Gantt chart

Grey bars are done work at their git log dates; blue bars are planned work at their expected times; a red border
marks a critical activity. The shaded column is 2026-11-27, the day without work, the dashed black line is the
status date (30 November) and the dashed red line the deadline (end of 6 December). The grey bars are the real
schedule, kept with AI coding agents, which COCOMO 81 above does not model.

![Gantt chart of the project](../calc/out/gantt.png)

### Critical path analysis

<!-- copied from ../calc/out/schedule.md, block "Critical path and probability of finishing by the deadline"; copy again after a calc rebuild -->

Critical path: A → C → H → M1 → N → P → R → S → T → U (length 11.433 working days).

Critical paths found: 6: A → C → H → M1 → N → P → R → S → T → U; A → D → H → M1 → N → P → R → S → T → U; A → E → H → M1 → N → P → R → S → T → U; A → E → I → J → M1 → N → P → R → S → T → U; A → F → H → M1 → N → P → R → S → T → U; A → G → H → M1 → N → P → R → S → T → U. The table uses the one with the largest variance (the first on a tie).

Project variance = sum of the variances on the critical path = 0.0000 + 0.0000 + 0.0000 + 0.0000 + 0.0625 + 0.0278 + 0.0156 + 0.0278 + 0.0156 + 0.0044 = 0.1537; σ = √0.1537 = 0.3921 days.

z = (deadline − length) / σ = (12 − 11.433) / 0.3921 = 1.445

P(finish by the deadline) = Φ(z) = 0.9258 (92.6 %).

Work on K, L, M and N started on the evening of 2026-11-30, while the network starts them on 2026-12-01, so the probability is conservative.

<!-- end of copied block -->

What the analysis shows:

- **The finish depends on one chain.** The critical path A → C → H → M1 → N → P → R → S → T → U takes 11.433 of the
  12 working days. After milestone M1 it is a single sequence: literature review and reference check
  (N), report sections and slides (P), PDF build (R), final check (S), names and matrix approval (T) and
  individual submission (U). A day lost on any of them moves the finish by a day.
- **The ties sit in the done work.** In all, 6 paths are critical because the done activities have no
  variance and several parallel engines finished on the same days. They add no risk; all of the project variance
  (0.1537) comes from the planned report activities.
- **Near-critical work.** The estimation and value calculations (K) and the design diagrams (L) have
  0.083 days of slack, the requirements catalogue (M) and the use-case and activity diagrams (O)
  0.042 days, and the screenshots and video (Q) 0.500 days. The literature review (N, te
  1.583 days) has none, so any delay to it delays the finish.
- **Probability.** With σ = 0.3921 days and z = 1.445, the chance of finishing by the deadline is
  92.6 %. Because the report work started on the evening before the network starts it, this figure is
  conservative. 5.10 uses it for schedule feasibility.
