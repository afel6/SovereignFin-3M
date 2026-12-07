---
marp: true
title: "SovereignFin-3M: cited answers over 10-K filings and ERP data"
paginate: true
style: |
  section { font-size: 24px; }
  pre { font-size: 17px; }
  table { font-size: 20px; }
---

# SovereignFin-3M: the problem

An analyst asks questions whose answers sit in two places:

- **filings**: SEC 10-K text ("What were Apple's total net sales in 2023?")
- **company records**: vendors, invoices and payments in an ERP database ("Which vendors did Apple pay late in 2023?", "Show the top anomalies for Tesla")

A chat model alone invents figures and cannot see private records. We need answers that

- quote their sources, so every figure can be checked,
- say "not found" instead of guessing,
- keep the databases on the analyst's machine: only the question and the evidence for its answer go to the model.

**Scope**: English questions over the 10-K dataset and a synthetic ERP database, read-only, on one machine. Out of scope: real ERP data, user accounts, cloud hosting, investment advice.

<!--
Time: 0:45
The answers an analyst needs sit in two places: the 10-K filings and the company's own ERP records. A chat model alone invents figures and cannot see private records, so our answers must cite their sources, say "not found" instead of guessing, and keep the data on the analyst's machine. The scope is English questions over the filings and a synthetic ERP database, read-only, on one machine. Real ERP data, user accounts, cloud hosting and investment advice are out of scope.
-->

<!-- Example questions are the dashboard's own examples: frontend/fallback/app.py -->
<!-- Scope line: docs/report/sections/02-problem-scope-stakeholders.md (Project scope: In scope; Out of scope). -->

---

# System overview

```text
question -> POST /ask (FastAPI, bound to 127.0.0.1)
         -> LangGraph supervisor, fixed graph:
            guard_in -> plan -> tools -> synthesize -> guard_out -> chart
                                  |
                                  +-- RAG over 10-K Q/A ...... Qdrant (dense + BM25)
                                  +-- named read-only SQL .... PostgreSQL (synthetic ERP)
                                  +-- anomaly scores ......... anomaly_scores table
                                  +-- knowledge graph ........ local triples + embeddings
         -> cited answer + optional chart
```

- **LLM**: a free hosted OpenAI-compatible API (NVIDIA build API). It receives the question and the retrieved evidence.
- **Everything else runs locally**: embeddings, Qdrant, PostgreSQL, the anomaly model, the knowledge graph.

<!--
Time: 0:40
A question goes to one API endpoint, and a fixed LangGraph graph answers it: screen the question, plan the route, run the tools, write, check, chart. The four tools are retrieval over 10-K passages, named read-only SQL, stored anomaly scores and the knowledge graph. Only the language model is hosted: it sees the question and the evidence, and everything else runs locally.
-->

<!-- source: README.md (intro) and orchestrator/graph.py (node order). No numbers on this slide. -->

---

# Requirements and use cases

<style scoped>section { font-size: 21px; }</style>

![bg right:48% fit](../../report/diagrams/out/usecase.png)

| Model element | Count |
|---|---|
| Stakeholders (SH) | 9 |
| Actors (ACT) | 6 |
| Use cases (UC) | 13 |
| Functional requirements (FR) | 27 |
| Non-functional requirements (NFR) | 16 |
| User stories (US) | 17 |

- UC-01 Ask a financial question includes route, gather evidence and check the answer against it
- Each requirement names its source (5.4)

<!--
Time: 0:35
The requirements come from document review, and each one names its source. The model has nine stakeholders, six actors, thirteen use cases, twenty-seven functional and sixteen non-functional requirements. The central use case, UC-01, asks a financial question: route it, gather the evidence, then check the answer against it.
-->

<!-- source: docs/report/model/catalogue.md (counted by ID); docs/report/diagrams/out/usecase.png -->

---

# Analysis models: Level 0 data flow diagram

<style scoped>section { font-size: 20px; padding: 20px 40px 56px; } h1 { font-size: 28px; margin: 0 0 4px; } p { text-align: center; margin: 0; }</style>

![h:560](../../report/diagrams/out/dfd-level0.png)

Processes 1 to 6 and stores D1 to D7. The context and Level 1 diagrams are in 5.6.

<!--
Time: 0:35
The Level 0 data flow diagram splits the system into six processes and seven data stores. Process 4, answer questions, is the core: it reads the ERP data, the passage index, the knowledge graph and the anomaly scores, and sends only the question, the evidence and the prompts to the LLM provider. The context and Level 1 diagrams are in the report.
-->

<!-- source: docs/report/diagrams/out/dfd-level0.png; docs/report/sections/06-analysis-models.md -->

---

# Design: class diagram of the question-answering graph

<style scoped>section { padding: 20px 40px 56px; } h1 { font-size: 28px; margin: 0 0 4px; } p { text-align: center; margin: 0; }</style>

![h:590](../../report/diagrams/out/class.png)

<!--
Time: 0:35
The class diagram shows the question-answering graph. Each step, from the input guard through the plan, the four tools, the draft, the output guard and the chart, reads one shared state and returns only the keys it changes. Each tool writes one tool result with its evidence, and the output guard checks the draft against that evidence.
-->

<!-- source: docs/report/diagrams/out/class.png (the question-answering graph); docs/report/sections/07-software-design.md -->

---

# Design: one question in sequence

1. The page sends `POST /ask/stream`; the API checks the body and starts the graph
2. Screen the question, then the fast model plans the route
3. The chosen tools run in parallel: 10-K passages, named SQL, anomaly scores, knowledge graph
4. The strong model writes the draft (a template when only database rows are used)
5. The check removes sentences whose figures the evidence does not hold
6. Each step is streamed to the page as it starts and ends, then the answer

The sequence diagram itself, in two parts, is in the backup slides.

<!--
Time: 0:40
Here is one question in time order. The page sends it to /ask/stream, the fast model plans the route, and the chosen tools run in parallel. The strong model writes the draft, the check removes every sentence whose figures the evidence does not hold, and each step streams to the page as it starts and ends.
-->

<!-- source: docs/report/diagrams/out/sequence-ask.png; docs/report/sections/07-software-design.md (Sequence diagram: a question through POST /ask/stream) -->

---

# Technical architecture

<style scoped>section { font-size: 21px; }</style>

![bg right:42% fit](../../report/diagrams/out/architecture.png)

- **Presentation**: app page, fallback dashboard, recorded-answers explorer
- **API**: FastAPI on 127.0.0.1:8000 (`/ask`, `/ask/stream`, dashboard endpoints)
- **Orchestration**: LangGraph supervisor, routing, answer checks, LLM client
- **Engines**: named SQL, anomaly scores, retrieval, knowledge graph
- **Data on this machine**: PostgreSQL 16.16 and Qdrant v1.20.2 in Docker, graph files, checkpoints
- **Security and privacy**: read-only database role and named queries, loopback only; only the question and its evidence go to the hosted LLM, which matters under KVKK (Law No. 6698)

<!--
Time: 0:40
The architecture has five layers: presentation, API, orchestration, engines, and the data on this machine. PostgreSQL and Qdrant run in Docker, and the API listens on 127.0.0.1 only. The database role is read-only and every query is a named one. Only the question and its evidence go to the hosted model, which matters under KVKK, the Turkish data protection law.
-->

<!-- source: docs/report/sections/08-technical-architecture.md (Overall architecture; Technology stack; Security and data privacy); docs/report/diagrams/out/architecture.png -->

---

# Alternatives and the weighted decision matrix

<style scoped>section { font-size: 18px; } table { font-size: 15px; }</style>

Scores 1 (poor) to 5 (best) for each criterion; a higher score is always better, so a low cost scores high; each column header gives the criterion's weight (team estimates, sum 1.00).

| Option | Requirement coverage (0.25) | Answer accuracy and citations (0.2) | Data privacy and KVKK (0.2) | Five-year cost (0.15) | Development effort (0.1) | Maintainability (0.05) | Scalability (0.05) | Weighted total |
|---|---|---|---|---|---|---|---|---|
| Local-first hybrid (chosen) | 5 | 4 | 4 | 4 | 2 | 4 | 3 | 4.00 |
| Fully hosted cloud | 5 | 4 | 2 | 2 | 4 | 3 | 5 | 3.55 |
| Rules-only BI and audit | 2 | 3 | 5 | 5 | 5 | 3 | 4 | 3.70 |
| One LLM over whole documents, no retrieval | 3 | 2 | 2 | 2 | 3 | 2 | 2 | 2.35 |

- Local-first hybrid (chosen): 0.25 × 5 + 0.2 × 4 + 0.2 × 4 + 0.15 × 4 + 0.1 × 2 + 0.05 × 4 + 0.05 × 3 = 4.00
- Ranking: 1. Local-first hybrid (chosen) 4.00; 2. Rules-only BI and audit 3.70; 3. Fully hosted cloud 3.55; 4. One LLM over whole documents, no retrieval 2.35
- The hybrid answers filing and ledger questions with citations and keeps the data on the machine; rules-only cannot answer filing questions, the hosted cloud sends ledgers and filings out of the organisation, one LLM over whole documents has no grounding to rows

<!--
Time: 0:45
We scored four options on seven weighted criteria; the weights are team estimates. The local-first hybrid wins with 4.00, ahead of rules-only BI at 3.70, a fully hosted cloud at 3.55 and one LLM over whole documents at 2.35. Rules-only cannot answer filing questions, the hosted cloud sends ledgers and filings out of the organisation, and one LLM over whole documents has no grounding in rows.
-->

<!-- source: docs/report/calc/out/matrix.md, written by `uv run --no-sync python -m docs.report.calc.build`; advantages and disadvantages: docs/report/sections/09-alternative-approaches.md -->

---

# Value: NPV, ROI, payback and how far they move

<style scoped>section { font-size: 20px; }</style>

- NPV = Σ net_t / (1 + r)^t, t = 0 to 5, r = 0.0934 = -202,368 + 26,373 + 73,730 + 67,432 + 61,672 + 56,404 = 83,242 USD (each term is rounded to the dollar; the total adds the unrounded terms).
- ROI = (total benefits − total costs) / total costs = (533,794 − 354,742) / 354,742 = 50.5 %.
- Payback = 2 + |cumulative net at year 2| / net cash flow of year 3 = 2 + 85,386 / 88,146 = 2.97 years.
- Discount rate r = 0.0934: Damodaran's cost of capital for software; salary and analyst pay: US BLS; fraud losses: ACFE 2026
- **Break-even**: NPV = 0 at 1.39 fraud cases a year; the base case assumes 2 (team estimate)
- **Stress cases**: benefits 30 % lower give NPV -37,690 USD; the development cost of the measured code size gives NPV -650,138 USD
- So the base case is positive but rests on two estimates a pilot should measure: the fraud cases avoided and the analyst time saved

<!--
Time: 0:45
Over five years at a discount rate of 9.34 percent, the NPV is 83,242 dollars, the ROI 50.5 percent and the payback 2.97 years. The base case breaks even at 1.39 fraud cases a year, against an assumed 2. With benefits 30 percent lower the NPV turns negative, so a pilot should first measure the fraud cases avoided and the analyst time saved.
-->

<!-- source: docs/report/calc/out/value.md and summary.md, written by `uv run --no-sync python -m docs.report.calc.build` (NPV, ROI and payback; Break-even; Sensitivity) -->

---

# Live demo

- **Console**: <https://afel6.github.io/SovereignFin-3M/finance/> (online, no server needed)
- **Live system** on this machine: `http://127.0.0.1:8000/finance`

1. **Overview**: what is owed on 31 Dec 2023, what falls due, what is past due
2. **Exceptions**: the unpaid invoices selected for review
3. **Knowledge graph**: select a company, then **Ask the agent**
4. **Ask**: a recorded answer that shows its sources

Synthetic payables, real company names; figures read once as of 31 Dec 2023.

<!--
Time: 3:00
This is the finance Console, online with no server behind it. Its payables are synthetic, with real company names, read once as of 31 December 2023, and every answer from the data shows its sources.
Overview (0:30): what is owed on 31 Dec 2023, what falls due within 30 days and what is past due.
Exceptions (0:40): the unpaid invoices selected for review, duplicates and splits first, then amount spikes; they can still be held.
Knowledge graph (0:50): drag and zoom, select a company for its facts and the record each comes from, then click Ask the agent.
Ask (0:40): click a listed question, for example "Which companies share vendors with Hilton?": a "Recorded demo answer" with "Sources shown". Do not type a question online: free questions need the local server.
Wrap-up (0:20): answers that show their sources, data that stay on the analyst's machine, and the details in the report.
Run commands for the live system: the backup slide "Demo: how to run it".
Fallback: if the network fails, play the demo part of the submitted video.
-->

<!-- source: README.md ("Three ways to look", item 1: the Console's online address and, with the API running, http://127.0.0.1:8000/finance; "For graders": figures read once from the demo database, synthetic payables, real company names, as of 31 Dec 2023). frontend/finance-preview/src/facts.js (PAGES: Overview, Exceptions, Knowledge graph, Ask); frontend/finance-preview/src/pages.js (V.overview: owed on 31 Dec 2023, due in 30 days, past due); frontend/finance-preview/src/review.js (V.exceptions: selected for review, can still be held, duplicates and splits, amount spikes; V.graph: the app page's graph in a frame); frontend/web/src/tabs/graph/FactsPanel.tsx ("Ask the agent" opens the Console's Ask page about the company); frontend/finance-preview/src/ask.js ("Recorded demo answer", "Sources shown", the listed questions, "Free questions need the local server."). No figures on this slide. -->

---

# Backup (not presented)

Not part of the 10-minute talk: these slides answer questions, and the report holds the details.

---

# Fact-finding and the fishbone diagram

<style scoped>section { font-size: 21px; }</style>

![bg right:55% fit](../../report/diagrams/out/fishbone.png)

- **Technique**: document review only, of 11 documents (DR-01 to DR-11: the 10-K dataset and its card, papers and documentation of the tools, the KVKK law text, the ACFE fraud report); no interviews, surveys or observation
- **Effect**: analysts cannot get fast, trustworthy answers that combine 10-K filings with ERP records
- Six cause groups: data, technology, process, people, security and law, cost
- A cause that no reviewed document states is labelled **team analysis**

<!-- source: docs/report/sections/04-fact-finding-requirements.md (Techniques used; Evidence: documents reviewed, DR-01 to DR-11; Fishbone table); docs/report/diagrams/out/fishbone.png -->

---

# Analysis models: activity diagram of UC-01 (1 of 2)

<style scoped>section { font-size: 20px; padding: 20px 40px; } h1 { font-size: 28px; margin: 0 0 4px; } p { text-align: center; margin: 0; }</style>

![h:620](img/activity-uc01-ask-top.png)

<!-- source: img/activity-uc01-ask-top.png = rows 0-2251 (top half, down to the join bar of the parallel tools) of docs/report/diagrams/out/activity-uc01-ask.png; docs/report/sections/06-analysis-models.md -->

---

# Analysis models: activity diagram of UC-01 (2 of 2)

<style scoped>section { font-size: 20px; padding: 20px 40px; } h1 { font-size: 28px; margin: 0 0 4px; } p { text-align: center; margin: 0; }</style>

![h:580](img/activity-uc01-ask-bottom.png)

Screen, route, run the chosen tools in parallel, write, check, chart.

<!-- source: img/activity-uc01-ask-bottom.png = rows 2252-4441 (bottom half) of docs/report/diagrams/out/activity-uc01-ask.png; docs/report/sections/06-analysis-models.md -->

---

# Decision table with rule reduction

<style scoped>section { font-size: 20px; } table { font-size: 18px; }</style>

Whether a question is refused, not found, sent back for clarification or answered (`orchestrator/routing.py`):

| Condition | Text | Code |
|---|---|---|
| C1 | The planner marked the question harmful | orchestrator/routing.py:278 |
| C2 | No tool is left once tools whose data miss the asked years are dropped | orchestrator/routing.py:288 |
| C3 | An SQL query that needs a company is chosen and no company is named | orchestrator/routing.py:290 |

| Rule | C1 C2 C3 | refuse | not_found | clarify | route |
|---|---|---|---|---|---|
| 1 | Y-- | X |  |  |  |
| 2 | NY- |  | X |  |  |
| 3 | NNY |  |  | X |  |
| 4 | NNN |  |  |  | X |

- Full table: 8 rules; merging rules with the same action that differ in one condition leaves 4
- Keyword routing (DT-1): 8 rules reduce to 5

<!-- source: docs/report/calc/out/decision_tables.md, written by `uv run --no-sync python -m docs.report.calc.build` -->

---

# Process model and work breakdown

<style scoped>section { font-size: 21px; }</style>

![bg right:50% fit](../../report/calc/out/wbs.png)

- **Incremental delivery in vertical slices** after a short plan-driven start that fixed the architecture and the interfaces between the parts
- Each increment was a working part of the system, from its data to its API, with its own tests, checked against its acceptance criteria before later work built on it
- The WBS covers the real history from the git log and the work left to 6 Dec

<!-- source: docs/report/sections/05-process-project-management.md (Chosen SDLC / process model; Work Breakdown Structure); docs/report/calc/out/wbs.png -->

---

# Effort: Function Point Analysis and COCOMO

<style scoped>section { font-size: 21px; }</style>

| Quantity | Value |
|---|---|
| UFP / TDI / VAF / AFP | 133 / 39 / 1.04 / 138.32 |
| KLOC (a) from FP / (b) measured | 3.320 / 9.674 |
| Basic effort PM (a / b) | 11.50 / 38.11 |
| EAF; intermediate effort PM (a / b) | 1.5412; 17.73 / 58.73 |
| Intermediate TDEV months (a / b) | 6.84 / 10.40 |

- UFP = 56 + 10 + 26 + 35 + 6 = 133; size (a) = AFP × 24 SLOC per FP; size (b) = measured code
- COCOMO models a conventional team without AI tools. The real project took 13 calendar days because the team worked with AI coding agents

<!-- source: docs/report/calc/out/summary.md, fpa.md and cocomo.md, written by `uv run --no-sync python -m docs.report.calc.build` -->

---

# Schedule: PERT, Gantt and critical path

<style scoped>section { font-size: 18px; padding: 20px 40px 56px; } h1 { font-size: 28px; margin: 0 0 4px; } p { text-align: center; margin: 0; } ul { margin: 6px 0 0; }</style>

![h:480](../../report/calc/out/gantt.png)

- Critical path A → C → H → M1 → N → P → R → S → T → U: 11.433 of 12 working days; P(finish by 6 Dec) = 92.6 % (z = 1.445)
- Done work is dated from the git log; only the planned work carries variance. This is the real schedule, worked with AI coding agents; COCOMO models a conventional team without AI tools (PERT network: next slide and 5.5)

<!-- source: docs/report/calc/out/summary.md, schedule.md and gantt.png, written by `uv run --no-sync python -m docs.report.calc.build` -->

---

# Schedule: the PERT network and its critical path

<style scoped>section { font-size: 18px; padding: 20px 40px 56px; } h1 { font-size: 28px; margin: 0 0 4px; } p { text-align: center; margin: 0; } ul { margin: 6px 0 0; }</style>

![h:540](../../report/calc/out/pert.png)

- Critical path A → C → H → M1 → N → P → R → S → T → U: 11.433 of 12 working days; P(finish by 6 Dec) = 92.6 % (z = 1.445). The network continues in a second row after M1

<!-- source: docs/report/calc/out/pert.png and summary.md, written by `uv run --no-sync python -m docs.report.calc.build` -->

---

# Design: class diagram of the engines (1 of 2)

<style scoped>section { padding: 20px 40px; } h1 { font-size: 28px; margin: 0 0 4px; } p { text-align: center; margin: 0; }</style>

![h:620](img/class-engines-top.png)

<!-- source: img/class-engines-top.png = rows 0-1073 (top part, above the rag_engine package) of docs/report/diagrams/out/class-engines.png (retrieval, SQL, anomaly scores, knowledge graph); docs/report/sections/07-software-design.md -->

---

# Design: class diagram of the engines (2 of 2)

<style scoped>section { padding: 20px 40px; } h1 { font-size: 28px; margin: 0 0 4px; } p { text-align: center; margin: 0; }</style>

![h:620](img/class-engines-bottom.png)

<!-- source: img/class-engines-bottom.png = rows 1074-2581 (bottom part, from the rag_engine package) of docs/report/diagrams/out/class-engines.png; docs/report/sections/07-software-design.md -->

---

# Design: one question in sequence (1 of 2)

<style scoped>section { padding: 20px 40px; } h1 { font-size: 28px; margin: 0 0 4px; } p { text-align: center; margin: 0; }</style>

![h:620](img/sequence-ask-top.png)

<!-- source: img/sequence-ask-top.png = rows 0-1583 (top part, up to the "Decision.routes chosen" branch) of docs/report/diagrams/out/sequence-ask.png; docs/report/sections/07-software-design.md -->

---

# Design: one question in sequence (2 of 2)

<style scoped>section { padding: 20px 40px; } h1 { font-size: 28px; margin: 0 0 4px; } p { text-align: center; margin: 0; }</style>

![h:620](img/sequence-ask-bottom.png)

<!-- source: img/sequence-ask-bottom.png = rows 1584-3772 (bottom part, from the "Decision.routes chosen" branch) of docs/report/diagrams/out/sequence-ask.png; docs/report/sections/07-software-design.md -->

---

# Design: states of one question

<style scoped>section { padding: 20px 40px 56px; } h1 { font-size: 28px; margin: 0 0 4px; } p { text-align: center; margin: 0; }</style>

![h:560](../../report/diagrams/out/state-question.png)

State machine of one question, with clarify turns.

<!-- source: docs/report/diagrams/out/state-question.png; docs/report/sections/07-software-design.md -->

---

# Design: run-time components

<style scoped>section { padding: 20px 40px 56px; } h1 { font-size: 28px; margin: 0 0 4px; } p { text-align: center; margin: 0; }</style>

![h:590](../../report/diagrams/out/component.png)

<!-- source: docs/report/diagrams/out/component.png; docs/report/sections/07-software-design.md -->

---

# Design: deployment

<style scoped>section { padding: 20px 40px 56px; } h1 { font-size: 28px; margin: 0 0 4px; } p { text-align: center; margin: 0; }</style>

![h:560](../../report/diagrams/out/deployment.png)

One machine, every service on 127.0.0.1; the LLM provider is the only outside service the server calls.

<!-- source: docs/report/diagrams/out/deployment.png; docs/report/sections/07-software-design.md -->

---

# Design patterns in the code

<style scoped>section { font-size: 20px; } table { font-size: 18px; }</style>

| Pattern | Where | Why |
|---|---|---|
| Strategy | `rag_engine/api.py:184` `_search(..., ranked)`: hybrid, dense-only or BM25-only ranking | The evaluation swaps one step and keeps the rest of the code the same |
| Decorator | `orchestrator/graph.py:124` `_timed(name, step)` wraps every traced step | Each step's time and status reach the trace in one place |
| Observer | `orchestrator/graph.py:117` `_report()` calls the `on_step` listener; `orchestrator/stream.py:88` subscribes | Only the streaming route listens; both routes run the same graph |
| Facade | One entry function per engine, for example `rag_engine/api.py:199` `search()`, `database/queries.py:215` `run_named()` | The supervisor calls each engine through one contract |

<!-- source: docs/report/sections/07-software-design.md (At least two software design patterns used, with the reason for each) -->

---

# Value: costs, benefits and cash flow (USD)

<style scoped>section { font-size: 19px; } table { font-size: 18px; }</style>

| Year | Total costs | Total benefits | Net | PV | Cumulative net |
|---|---|---|---|---|---|
| 0 | 202,368 | 0 | -202,368 | -202,368 | -202,368 |
| 1 | 30,475 | 59,310 | 28,836 | 26,373 | -173,533 |
| 2 | 30,475 | 118,621 | 88,146 | 73,730 | -85,386 |
| 3 | 30,475 | 118,621 | 88,146 | 67,432 | 2,760 |
| 4 | 30,475 | 118,621 | 88,146 | 61,672 | 90,906 |
| 5 | 30,475 | 118,621 | 88,146 | 56,404 | 179,052 |

- Development cost = 17.72628 PM × 11,331.67 = 200,868 USD (year 0), plus hardware 1,500 USD. This prices the intermediate COCOMO effort for a conventional team; the real project worked with AI coding agents
- Analyst time = 5 analysts × 4 h/week × 48 weeks × 40.23 USD/h = 960 h × 40.23 = 38,621 USD a year.
- Fraud loss avoided = 2 cases × (150,000 − 70,000) × 0.5 = 80,000 USD a year.
- The reference organisation and its 69 companies are the **synthetic** ERP data; assumptions are team estimates or cite their source

<!-- source: docs/report/calc/out/value.md, written by `uv run --no-sync python -m docs.report.calc.build` (Development and operating costs; Tangible benefits; Cash-flow table) -->

---

# The data

**SEC 10-K question/answer snippets** (Hugging Face `virattt/financial-qa-10K`)

- 7000 raw rows; cleaning drops empty, non-English and exact-duplicate rows: **6987 rows kept**
- 69 companies, one filing year each
- A dev split for tuning and a held-out test split (5564 questions) for the results

**Synthetic ERP database** (seeded generator, PostgreSQL)

- **69 companies, 1788 vendors, 149286 transactions**
- Injected anomaly types: amount_spike, duplicate_invoice, split_payment, new_vendor_large, weekend_payment
- Anomaly labels never enter the database; they are used only to train and evaluate

<!-- source: docs/contracts.md (raw-input "Rows: 7000"; drop-rules "6987 rows are kept") -->
<!-- source: docs/tasks/M7-safety-test-suite.md ("10-K snippets of 69 companies, each with a single filing year") -->
<!-- source: evaluation/retrieval/results_test.md (5564 test queries) -->
<!-- source: data_pipeline/tests/test_synth.py (assert len(companies) == 69) -->
<!-- source: evaluation/kg/results.md ("the 1788 vendor names") -->
<!-- source: evaluation/rdl/results.md ("68% of 149286"; positive class = the five injected types) -->

---

# Retrieval over the 10-K snippets

<style scoped>section { font-size: 21px; }</style>

- One Qdrant collection of passages, two vectors per passage:
  - dense: `BAAI/bge-small-en-v1.5`
  - sparse: BM25 (`Qdrant/bm25`)
- The two candidate lists are fused with **reciprocal rank fusion (RRF)**
- When the question names a company, the search is filtered to its ticker

| Test split | Queries | Recall@1 | Recall@5 | Recall@10 | MRR@10 |
|---|---|---|---|---|---|
| ticker filter on (question names the company) | 1782 | 0.700 | **0.911** | 0.960 | 0.795 |
| ticker filter off (the same questions) | 1782 | 0.690 | 0.868 | 0.915 | 0.771 |
| dataset's own ticker, every question (upper bound) | 5564 | 0.765 | 0.934 | 0.968 | 0.842 |

- Same questions, filter on vs off: Recall@5 **0.911 vs 0.868**
- 0.934 is an upper bound: the system cannot know the company of a question that does not name it
- No setting was chosen on the test split

<!-- source: evaluation/retrieval/results_test.md (all three table rows; "it is an upper bound"; "The second and third rows compare the ticker filter on and off on the same questions"; models; "No setting was chosen on the test split") -->

---

# The orchestrator

<style scoped>section { font-size: 21px; }</style>

- **Fixed graph**, no open-ended agent loop: screen the question, plan the route, run the tools, draft, check, chart
- **At most 2 LLM calls** per question: a fast model plans, a strong model writes the answer (each call may add one JSON repair request). Database-only questions take 1 call: the answer is a template over the fetched rows
- **Numbers check**: a sentence stays only when the evidence it cites backs its figures; otherwise it is removed, and if what remains still fails the check the answer becomes "not found"
- **Citations**: an answered reply cites at least one source
- **Safety**: harmful requests are refused; SQL runs only as named, parameterised queries under a read-only role; request bodies over 32 KiB get 413; every server string is plain text
- **Cost of the check**: on the benchmark it acted on 3 of the system's 10-K answers, and all 3 ended "not found" (the baseline answered them, matching 1 of the 2 numeric golds). With the check off: strict numeric match 0.947 vs 0.920, citation correct 0.925 vs 0.900, within noise (McNemar p 0.500 and 0.250)

<!-- source: docs/contracts.md (timeouts block: "At most 2 LLM calls per question (plan, then answer)"); orchestrator/nodes.py (synthesize_node: with no 10-K or KG evidence the answer is answer.template over the rows, with no model call) -->
<!-- source: docs/contracts.md (answered has at least 1 citation; 413 over 32 KiB; read-only role + named queries; plain text; timeouts block: "A call may add one JSON repair request") -->
<!-- source: evaluation/core/results.md (Notes, first bullet: the answer check acted on 3 system 10-K rows, 3/3 ended not found, the baseline answered 3/3 and matched in 1/2 with a numeric gold; "10-K questions" table, system_guard_off row: numeric match 0.947, cite correct 0.925; "Paired comparisons", system minus system_guard_off: McNemar p 0.500 and 0.250, not significant) -->
<!-- Each call may be retried: docs/contracts.md timeouts block, "20 s per attempt; at most 2 retries (3 attempts)". -->

---

# Anomaly detection: GBDT vs GNN

Test window Oct-Dec 2023: 28622 transactions, 421 positives (base rate 0.015). 5 seeds, mean ± sd.

| Model | test AUPRC | test ROC-AUC |
|---|---|---|
| B0 rules | 0.168 ± 0.000 | 0.855 ± 0.000 |
| B1 GBDT | **0.999 ± 0.001** | 1.000 ± 0.001 |
| B2 GNN | 0.974 ± 0.004 | 0.999 ± 0.000 |

- GNN minus GBDT AUPRC: **-0.025, 95% CI [-0.038, -0.013]**: the GNN is worse
- The stored scores come from the GBDT (higher validation AUPRC)
- **101394 of 149286 stored scores (68%) are in-sample**: the model was fitted on the train window and then scores every transaction. Only the test window is fully held out

<!-- source: evaluation/rdl/results.md (Split table: test 28622 / 421; base rate 0.015; Main results; "GNN vs GBDT"; "Production model") -->

---

# Knowledge graph: reachability

<style scoped>section { font-size: 21px; }</style>

- **6447 triples**, built offline from the ERP tables and the ticker list (4 relations); facts found by embedding similarity go into the prompt
- KG on vs off, 93 questions about held-out companies:

| Level | KG on | KG off |
|---|---|---|
| retrieval, gold value in evidence (all 93) | 77/93 | 8/93 |
| same, without pays_late_to (never routed to the KG) | 69/69 | 0/69 |
| live LLM, gold value in the answer (20 questions) | 17/20 | 3/20 |
| same, without pays_late_to | 14/14 | 0/14 |

- The facts come from the ERP data, so KG off can hardly reach them: the gap shows that the KG route makes them **reachable**, not better retrieval. The live sample illustrates; it does not measure
- The hold-out matters only for AtlasKV training: the KG lookup indexes every company's facts
- **AtlasKV**: a Colab notebook is prepared; it has **not been run yet**

<!-- source: 6447 is not in a committed file: counted in data/kg/kg_triples.parquet, which `uv run python -m atlas_kv build` writes (git-ignored): operates_in_sector 69, supplied_by 4138, pays_late_to 194, shares_vendor_with 2046. -->
<!-- source: evaluation/kg/results.md (run at a009cad; retrieval level "all" and "all except pays_late_to"; end to end "all" and "all except pays_late_to"; "the KG lookup indexes every company's triples"; "KG off can hardly reach these facts": only 14 of the 1788 vendor names appear in the 10-K corpus, the sector label is in the 10-K text of 2 of the 8 held-out companies; AtlasKV "has not been run"). Notebook: notebooks/atlaskv_colab.ipynb -->

---

# Core benchmark: 10-K questions

<style scoped>section { font-size: 17px; } table { font-size: 17px; }</style>

System vs **plain dense RAG** (dense-only top 5, one strong-model call, no check). 120 test-split questions, 80 with a numeric answer.

| 10-K questions | system | baseline |
|---|---|---|
| numeric match (n=80) | 0.925 | 0.875 |
| citation correct | 0.900 | 0.825 |
| not found | 0.075 | 0.092 |
| answered but wrong | 2 | 3 |
| latency p50 / p95 (ms) | 4172 / 7388 | 2427 / 6017 |

- Numeric match difference **+0.050: the same within noise** (strict rule, n=75: +0.053, 95% CI -0.013 to +0.133)
- Citation correct difference +0.075, and the two paired tests disagree: the bootstrap 95% CI +0.008 to +0.142 excludes zero (**significant at the 95% level**); exact McNemar on the 14 vs 5 questions only one arm got right gives **p = 0.064, not significant**
- The system is slower (2 calls vs 1). Latency leaves out pacing waits, and no ask here waited after a rate-limit reply. p50 about 16% (system) and 33% (baseline) above the previous run (688a60a); the code changed between the runs, and the free service's latency varies from run to run

![bg right:30% 90%](../../../evaluation/core/accuracy.png)

<!-- source: evaluation/core/results.md (run at a009cad; "10-K questions" table: lenient match for numeric match (n=80), cite correct, not found, wrong, p50/p95; Method: the baseline makes one model call with no answer check; "Paired comparisons on 10-K questions", system minus baseline: numeric_match +0.053, CI -0.013 to +0.133, p 0.289; citation_correct +0.075, CI +0.008 to +0.142, 14 / 5, McNemar p 0.064, verdict "significant at the 95% level" from the CI; Method: "Latency excludes the harness's own pacing waits"). evaluation/core/arms.py (BASELINE_K = 5: dense top 5). evaluation/core/runs.csv (backoff_429_ms is 0 on the latest row of every 10-K system and baseline ask). Previous run: evaluation/core/results.md at be55c15 (results of 688a60a; commits of the development history), "10-K questions" table p50; the rise is this run's p50 over that one, rounded. -->

---

# Core benchmark: database questions

<style scoped>section { font-size: 18px; } table { font-size: 18px; }</style>

System only (the baseline has no database access):

| kind | n | numeric match | citation correct | p50 / p95 (ms) |
|---|---|---|---|---|
| SQL | 15 | 1.000 (12 numeric) | 15/15 | 1443 / 1798 |
| anomaly | 15 | n/a | **15/15** | 1364 / 3344 |

- Anomaly 15/15 is **in-sample**: an earlier run missed 5 of these 15 ("the 5 biggest red flags") and the routing change was made for them; it checks routing and quoting (a top-scored transaction is cited), not detection
- **Held out** (15 companies the answering code never names, worded without the routing rules): SQL citation correct 61/75, numeric match 53/60; anomaly 15/15
- **Two-source** (a 10-K part and an ERP part): both right and cited 16/20; baseline 0/20 (no database route)
- 640 asks over four arms, none ended in an error; 191 of 1246 model attempts got HTTP 429 and were asked again
- Targets: strict numeric match 0.920 >= 0.6 **PASS**; p95 without 429 backoff 6.5 s over all 260 system asks (7.1 s over the 150 core questions) <= 15.0 s **PASS**


<!-- source: evaluation/core/results.md (run at a009cad; "Database questions (system)" table: sql, anomaly, heldout_sql 61/75, heldout_anomaly 15/15; first bullet under it: the anomaly change was made after the first run missed 5 of these 15, in-sample; held-out bullet: 15 companies, wordings written without access to the routing rules; last bullet: anomaly gold is every transaction tied at the company's top score, so the metric checks routing and quoting, not detection; "Two-source questions": 16/20 and 0/20, the baseline has no route to the ERP database; Method: model attempts 1246, rate limited 191, no ask ended in an error, progress per arm; Targets table: 0.920, 6.5) -->
<!-- source: evaluation/core/results.csv (numpy 95th percentile of latency_excl_429_ms: 6548 ms over the 260 system rows, the 6.5 s of the Targets table; 7113 ms over the 150 system rows of questions.csv, the 7.1 s that `python verify.py` recomputes as core.system.p95_excl_429_s); heldout_sql numeric match 53/60: `python verify.py` (heldout.sql.system.numeric_match) -->

---

# Engineering

<style scoped>section { font-size: 21px; }</style>

- **Tests**: on the main branch at commit 43b4dbb (2026-12-01), 5724 tests passed, 156 deselected, with 97.61% coverage (gate: lock check, ruff, pytest with coverage; it fails under 80%); `python verify.py`: 72 of 72 claims pass
- Tests run offline: a stub LLM, fake engines and mocked HTTP; PostgreSQL and real-data tests carry their own markers
- **CI** (GitHub Actions):
  - lint-unit (every pull request and push to main): secret scan, path-guard self-test, the gate
  - verify (same triggers): `python verify.py` recomputes the headline numbers, Python 3.11 and 3.13, Ubuntu and Windows
  - integration (same triggers): rebuilds a test PostgreSQL database and runs the integration tests
  - path-guard (pull requests to main): a contributor's changes must stay inside their task's allowed paths
- **Security by design**: keys only in a local `.env`; read-only database role at query time; named, parameterised SQL; request body cap; loopback-only server; plain-text rendering of every server string; CI rejects committed key patterns

<!-- source: not in a committed file: `uv run python scripts/gate.py` (lock check, `ruff check`, `ruff format --check`, `pytest --cov`) and `python verify.py`, run on 2026-12-01 in a fresh clone of the main branch at commit 43b4dbb (the merge of pull request #14), printed "gate: all checks passed.", "5724 passed, 156 deselected", a total coverage of 97.61 % (11586 statements, 277 missed) and "all 72 claims pass"; 5.12 of the report gives the same run. -->
<!-- source: pyproject.toml (fail_under = 80); .github/workflows/ci.yml (jobs lint-unit, verify, integration; on pull_request and push to main; verify runs `python verify.py` on ubuntu-latest and windows-latest with Python 3.11 and 3.13); .github/workflows/path-guard.yml (on pull_request to main) -->

---

# Limits

<style scoped>section { font-size: 21px; }</style>

- **Synthetic ERP data**: the anomalies are injected by a seeded generator; detection results do not carry over to real records
- **The GNN is worse than the GBDT** (AUPRC -0.025, CI below 0); the stored scores come from the GBDT
- **Scores partly in-sample**: 68% of stored anomaly scores were fitted on
- **The KG comparison shows reachability**, not better retrieval; the live KG sample has 20 questions; KG lists can be partial (the lookup returns 8 facts)
- **Small benchmark**: 80 numeric questions; numeric match +0.050 is within noise; on citation +0.075 the bootstrap and McNemar readings disagree (see the 10-K slide); the core anomaly 15/15 is in-sample
- **AtlasKV is not run yet**
- **One free LLM provider** (NVIDIA build API, free tier), whose latency varies from run to run; a local model (Ollama) is a future option
- **Live system on one machine**: the API, with its app page at `/app`, and the Streamlit dashboard listen on 127.0.0.1; the published demo is a static page of recorded answers, with no server behind it

<!-- source: evaluation/rdl/results.md (-0.025, CI; 68% of 149286) -->
<!-- source: evaluation/kg/results.md (live sample size 20; AtlasKV not run); docs/contracts.md (knowledge-api: lookup k = 8) -->
<!-- source: evaluation/core/results.md (run at a009cad; lenient match n=80, 0.925 and 0.875; "Paired comparisons": citation_correct +0.075, CI +0.008 to +0.142, McNemar p 0.064; anomaly 15 of 15 in-sample) -->
<!-- source: README.md (intro: the local mode is a future option; "Known limitations" has the full list) -->

---

# Demo: how to run it

```bash
docker compose up -d                            # PostgreSQL + Qdrant
uv run --env-file .env python -m orchestrator   # API on 127.0.0.1:8000
uv run streamlit run frontend/fallback/app.py   # from the repository root
```

- The project's `.streamlit/config.toml` keeps the dashboard on 127.0.0.1 with no usage statistics
- Open `http://127.0.0.1:8501` and try the example questions
- No key or data yet? Start the mock API instead: `uv run uvicorn orchestrator.mock_server:app --port 8000`
- First-time setup (dependency groups, data, database, index, knowledge graph): the repository README, "Run it from scratch"

<!-- source: README.md ("Quick start"; "Run it from scratch", step 5 "API and dashboard"); .streamlit/config.toml. -->

---

# Demo: the dashboard

![h:470](img/dashboard-answer.png)

<!-- Screenshot: the dashboard answering one of its example questions on this machine, with the cited 10-K passage. -->

---

# Demo: the app page

- The running API also serves the app page: open `http://127.0.0.1:8000/app`
- Five tabs: Red flags, Data, Agent, Knowledge graph, Evidence
- When the API answers `/health`, the page reads live data from it; the corner badge says `Live: 127.0.0.1:8000`
- No server? Open `frontend/web/dist/index.html` from disk: it shows the recorded snapshot built into the page (`Recorded snapshot`), and its Agent tab replays recorded answers

<!-- source: README.md ("For graders", step 4 "Browse the app page"; "Run it from scratch", step 5 "API, app page and dashboard": the /app URL, the five tabs, "Opened from disk ... shows the recorded snapshot built into it, and its Agent tab replays recorded answers"). orchestrator/dashboard/routes.py (GET /app serves frontend/web/dist/index.html). frontend/web/src/app/App.tsx (TABS; ModeBadge: "Live: <host>" or "Recorded snapshot"). frontend/web/src/lib/source.ts (probeHealth: a page opened from disk stays recorded; otherwise live only when /health answers). frontend/web/src/tabs/Agent.tsx (recorded mode shows RecordedList). No numbers on this slide. -->

---

# App: red flags

<style scoped>section { font-size: 21px; }</style>

Invoices whose stored anomaly score is 0.5 or more: flagged invoices per company and event month (left) and why they were flagged (right). The column bands mark the training window (in-sample), the validation months and the held-out test months. A flag can carry more than one reason; picking a reason filters the table of top red flags. Live, each count comes from a named read-only query over PostgreSQL (the Σ mark names it).

![w:660](../../report/screenshots/red-flags-heatmap-and-reasons.png)

<!-- Screenshot: docs/report/screenshots/red-flags-heatmap-and-reasons.png (1920x1080), the Red flags tab live from the local API and database, the same image report section 5.12 shows; the export needs --allow-local-files, as for the other local images. -->
<!-- source: frontend/web/src/tabs/RedFlags.tsx and frontend/web/src/tabs/redflags/ (Heatmap, Reasons, FlagTable) read the redflags shape; frontend/web/src/lib/source.ts (getShape: GET /api/dashboard/<shape> live, the snapshot when recorded). orchestrator/dashboard/shapes.py builds it from the named queries dash_flag_heatmap, dash_flag_reasons and dash_flag_windows (the training, validation and held-out bands) in database/queries/. database/queries.py (FLAG_MIN_SCORE = 0.5: flagged = score at least 0.5, latest model version). frontend/web/src/components/Mark.tsx (Σ "Summed by a read-only database query"). The counts on screen (flags per company, such as 69 for NKE, and flagged invoices per reason, 746 to 104) equal the committed snapshot, frontend/web/src/data/snapshot.json (redflags.heatmap rows summed per ticker; redflags.reasons invoice_count). -->

---

# App: the agent

<style scoped>section { font-size: 21px; }</style>

Live, each step (plan, the four tools, write, check, chart) lights up with its time as the server streams it; a skipped tool stays dashed. Here the finished trace: 10-K retrieval and the knowledge graph ran, SQL and anomaly were skipped, then the cited answer.

![w:660](img/app-agent.png)

<!-- Screenshot: the app page at 1280x800, live from the local API, after the question "Which companies share a vendor with Apple Inc.?". -->
<!-- source: frontend/web/src/tabs/Agent.tsx (live mode asks; recorded mode replays); frontend/web/src/tabs/agent/Trace.tsx (steps plan, rag, sql, anomaly, kg, write, check, chart; a skipped step is dashed, a finished one fills with its ms); frontend/web/src/tabs/agent/AnswerCard.tsx and Citations.tsx; frontend/web/src/lib/stream.ts (POST /ask/stream, falls back to POST /ask); orchestrator/stream.py (step events, then the answer). README.md ("Run it from scratch", step 5: "watch each step (plan, the tools, write, check, chart) light up with its time as the server sends it"). No numbers on this slide. -->

---

# App: the knowledge graph

<style scoped>section { font-size: 21px; }</style>

The facts around one company in 3D, coloured by relation; click a node for its facts and the record each comes from. A flat view is one click away.

![w:660](img/app-graph.png)

<!-- Screenshot: the app page at 1280x800, live from the local API, around Electronic Arts Inc. The relation counts on screen (6447 facts: supplied by 4138, pays late to 194, shares a vendor with 2046, operates in sector 69) are the ones on the "Knowledge graph: reachability" slide; they are not in a committed file. -->
<!-- source: frontend/web/src/tabs/Graph.tsx (one company's neighbourhood, or under Show all the most connected nodes of the whole graph; reads the kg shape); frontend/web/src/tabs/graph/Graph3D.tsx (three.js through 3d-force-graph; link colour by relation); frontend/web/src/tabs/graph/GraphToolbar.tsx (the Flat view / 3D view button); frontend/web/src/tabs/graph/FactsPanel.tsx ("source: <source_ref>"). orchestrator/dashboard/shapes.py (_kg_rows reads data/kg/kg_triples.parquet: head, relation, tail, source_id; git-ignored, written by `uv run python -m atlas_kv build`). -->
