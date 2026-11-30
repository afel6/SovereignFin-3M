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

<!-- Example questions are the dashboard's own examples: frontend/fallback/app.py -->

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

<!-- source: README.md (intro) and orchestrator/graph.py (node order). No numbers on this slide. -->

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

<style scoped>section { font-size: 21px; }</style>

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

![bg right:38% fit](../../../evaluation/core/accuracy.png)

<!-- source: evaluation/core/results.md (run at a009cad; "10-K questions" table: lenient match for numeric match (n=80), cite correct, not found, wrong, p50/p95; Method: the baseline makes one model call with no answer check; "Paired comparisons on 10-K questions", system minus baseline: numeric_match +0.053, CI -0.013 to +0.133, p 0.289; citation_correct +0.075, CI +0.008 to +0.142, 14 / 5, McNemar p 0.064, verdict "significant at the 95% level" from the CI; Method: "Latency excludes the harness's own pacing waits"). evaluation/core/arms.py (BASELINE_K = 5: dense top 5). evaluation/core/runs.csv (backoff_429_ms is 0 on the latest row of every 10-K system and baseline ask). Previous run: evaluation/core/results.md at be55c15 (results of 688a60a; commits of the development history, which are not on GitHub), "10-K questions" table p50; the rise is this run's p50 over that one, rounded. -->

---

# Core benchmark: database questions

<style scoped>section { font-size: 21px; }</style>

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

![bg right:34% fit](../../../evaluation/core/latency.png)

<!-- source: evaluation/core/results.md (run at a009cad; "Database questions (system)" table: sql, anomaly, heldout_sql 61/75, heldout_anomaly 15/15; first bullet under it: the anomaly change was made after the first run missed 5 of these 15, in-sample; held-out bullet: 15 companies, wordings written without access to the routing rules; last bullet: anomaly gold is every transaction tied at the company's top score, so the metric checks routing and quoting, not detection; "Two-source questions": 16/20 and 0/20, the baseline has no route to the ERP database; Method: model attempts 1246, rate limited 191, no ask ended in an error, progress per arm; Targets table: 0.920, 6.5) -->
<!-- source: evaluation/core/results.csv (numpy 95th percentile of latency_excl_429_ms: 6548 ms over the 260 system rows, the 6.5 s of the Targets table; 7113 ms over the 150 system rows of questions.csv, the 7.1 s that `python verify.py` recomputes as core.system.p95_excl_429_s); heldout_sql numeric match 53/60: `python verify.py` (heldout.sql.system.numeric_match) -->

---

# Engineering

<style scoped>section { font-size: 21px; }</style>

- **Tests**: at commit ea5d586 (2026-11-30), 5348 tests passed with 97.55% coverage (gate: lock check, ruff, pytest with coverage; it fails under 80%)
- Tests run offline: a stub LLM, fake engines and mocked HTTP; PostgreSQL and real-data tests carry their own markers
- **CI** (GitHub Actions):
  - lint-unit (every pull request and push to main): secret scan, path-guard self-test, the gate
  - verify (same triggers): `python verify.py` recomputes the headline numbers, Python 3.11 and 3.13, Ubuntu and Windows
  - integration (same triggers): rebuilds a test PostgreSQL database and runs the integration tests
  - path-guard (pull requests to main): a contributor's changes must stay inside their task's allowed paths
- **Security by design**: keys only in a local `.env`; read-only database role at query time; named, parameterised SQL; request body cap; loopback-only server; plain-text rendering of every server string; CI rejects committed key patterns

<!-- source: not in a committed file: the gate's steps after its dependency sync (scripts/gate.py: `uv run --no-sync ruff check`, `ruff format --check`, `pytest --cov`), run on 2026-11-30 on commit ea5d586 (a commit of the development history, which is not on GitHub), printed "All checks passed!", "5348 passed, 154 deselected" and "Total coverage: 97.55%". -->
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
- **Local-only demo**: the server binds 127.0.0.1; nothing is deployed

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

![w:900](img/dashboard-answer.png)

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

Invoices whose stored anomaly score is 0.5 or more, by company, month and reason, with one worked example from the held-out test window. Live, each count comes from a named read-only query over PostgreSQL (the Σ mark names it); ✓ marks a number `python verify.py` recomputes.

![w:660](img/app-redflags.png)

<!-- Screenshot: the app page at 1280x800, live from the local API and database. Its headline counts (2512 flagged of 149286 invoices, 69 of 69 companies) equal the committed snapshot, frontend/web/src/data/snapshot.json (summary.totals: flagged_count, txn_count, flagged_companies, company_count). -->
<!-- source: frontend/web/src/tabs/RedFlags.tsx and frontend/web/src/tabs/redflags/ (Hero, Exhibit, Caveats, Heatmap, Reasons, FlagTable) read the summary, redflags and results shapes; frontend/web/src/lib/source.ts (getShape: GET /api/dashboard/<shape> live, the snapshot when recorded). orchestrator/dashboard/shapes.py builds the shapes from the named dash_* queries in database/queries/ (dash_summary, dash_flag_heatmap, dash_flag_reasons, dash_flag_windows, dash_top_flags, dash_exhibit) and the committed evaluation results. database/queries.py (FLAG_MIN_SCORE = 0.5: flagged = score at least 0.5, latest model version). frontend/web/src/components/Mark.tsx (Σ "Summed by a read-only database query", ✓ "Recomputed by python verify.py", § "Read from a committed results file"). -->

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
