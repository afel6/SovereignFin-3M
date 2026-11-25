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

- One Qdrant collection of passages, two vectors per passage:
  - dense: `BAAI/bge-small-en-v1.5`
  - sparse: BM25 (`Qdrant/bm25`)
- The two candidate lists are fused with **reciprocal rank fusion (RRF)**
- When the question names a company, the search is filtered to its ticker

| Test split | Queries | Recall@1 | Recall@5 | Recall@10 | MRR@10 |
|---|---|---|---|---|---|
| ticker filter on | 5564 | 0.765 | **0.934** | 0.968 | 0.842 |
| ticker filter off (question names the company) | 1782 | 0.690 | 0.868 | 0.914 | 0.770 |

No setting was chosen on the test split.

<!-- source: evaluation/retrieval/results_test.md (both table rows, models, "no setting was chosen on this split") -->

---

# The orchestrator

<style scoped>section { font-size: 21px; }</style>

- **Fixed graph**, no open-ended agent loop: screen the question, plan the route, run the tools, draft, check, chart
- **At most 2 LLM calls** per question: a fast model plans, a strong model writes the answer. Database-only questions take 1 call: the answer is a template over the fetched rows
- **Numbers check**: a sentence stays only when the evidence it cites backs its figures; otherwise it is removed, and if what remains still fails the check the answer becomes "not found"
- **Citations**: an answered reply cites at least one source
- **Safety**: harmful requests are refused; SQL runs only as named, parameterised queries under a read-only role; request bodies over 32 KiB get 413; every server string is plain text
- **Cost of the check**: on the benchmark it acted on 6 of the system's 10-K answers and turned 5 into "not found"; that traded 3 correct answers for 1 wrong answer avoided

<!-- source: evaluation/core/results.md ("Latency" bullet: two model calls per 10-K question, one for database questions) -->
<!-- source: docs/contracts.md (answered has at least 1 citation; 413 over 32 KiB; read-only role + named queries; plain text) -->
<!-- source: evaluation/core/results.md ("What the guard costs and saves": 6 answers, 5 not_found, 3 correct for 1 wrong) -->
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
| retrieval, gold value in evidence (all 93) | 57/93 | 9/93 |
| same, without pays_late_to (never routed to the KG) | 49/69 | 1/69 |
| live LLM, gold value in the answer (20 questions) | 14/20 | 4/20 |

- The facts come from the ERP data, so KG off can hardly reach them: the gap shows that the KG route makes them **reachable**, not better retrieval. The live sample illustrates; it does not measure
- **AtlasKV**: a Colab notebook is prepared; it has **not been run yet**

<!-- source: 6447 is not in a committed file: counted in data/kg/kg_triples.parquet, which `uv run python -m atlas_kv build` writes (git-ignored): operates_in_sector 69, supplied_by 4138, pays_late_to 194, shares_vendor_with 2046. -->
<!-- source: evaluation/kg/results.md (retrieval level "all" and "all except pays_late_to"; end to end "all"; "KG off can hardly reach these facts": only 14 of the 1788 vendor names appear in the 10-K corpus, the sector label is in the 10-K text of 2 of the 8 held-out companies; AtlasKV "has not been run"). Notebook: notebooks/atlaskv_colab.ipynb -->

---

# Core benchmark: 10-K questions

<style scoped>section { font-size: 21px; }</style>

System vs **plain dense RAG** (dense-only top 5, one strong-model call, no check). 120 test-split questions, 80 with a numeric answer.

| 10-K questions | system | baseline |
|---|---|---|
| numeric match (n=80) | 0.900 | 0.887 |
| citation correct | 0.875 | 0.817 |
| not found | 0.092 | 0.100 |
| answered but wrong | 1 | 1 |
| latency p50 / p95 (ms) | 6039 / 10361 | 3266 / 6221 |

- Numeric match difference **+0.013, 95% CI -0.075 to +0.100: within noise**
- The system cites the right passage more often on this sample; it is slower (2 calls vs 1)

![bg right:38% fit](../../../evaluation/core/accuracy.png)

<!-- source: evaluation/core/results.md ("10-K questions" table; paired bootstrap line; Method: dense-only top-5 plus one strong-model call, no guard) -->

---

# Core benchmark: database questions

<style scoped>section { font-size: 21px; }</style>

System only (the baseline has no database access):

| kind | n | numeric match | citation correct | p50 / p95 (ms) |
|---|---|---|---|---|
| SQL | 15 | 1.000 (12 numeric) | 15/15 | 2451 / 4254 |
| anomaly | 15 | n/a | **15/15** | 2004 / 2153 |

- Anomaly: **10/15 before** red-flag questions ("the 5 biggest red flags") were answered from the anomaly scores, **15/15 after**
- 270 asks, 0 errors, 0 HTTP 429 replies
- Targets: numeric match 0.900 >= 0.6 **PASS**; p95 over all 150 system questions, without 429 backoff, 9.9 s <= 15.0 s **PASS**

![bg right:40% fit](../../../evaluation/core/latency.png)

<!-- source: evaluation/core/results.md ("System on database questions" table; "Database questions" bullet: 15 of 15, 10 of 15 before; "Reading the rows": 270 asks, 0 errors, 0 HTTP 429; Targets table: 0.900, 9.9) -->
<!-- source: evaluation/core/results.csv (150 system rows; numpy 95th percentile of latency_excl_429_ms = 9851 ms, the 9.9 s of the Targets table) -->

---

# Engineering

<style scoped>section { font-size: 21px; }</style>

- **Tests**: 3764 tests pass, coverage 97.33% (gate: lock check, ruff, pytest with coverage; it fails under 80%)
- Tests run offline: a stub LLM, fake engines and mocked HTTP; PostgreSQL and real-data tests carry their own markers
- **CI** (GitHub Actions):
  - lint-unit (every pull request and push to main): secret scan, path-guard self-test, the gate
  - integration (same triggers): rebuilds a test PostgreSQL database and runs the integration tests
  - path-guard (pull requests to main): a contributor's changes must stay inside their task's allowed paths
- **Security by design**: keys only in a local `.env`; read-only database role at query time; named, parameterised SQL; request body cap; loopback-only server; plain-text rendering of every server string; CI rejects committed key patterns

<!-- source: not in a committed file: `uv run --no-sync python scripts/gate.py` on 2026-11-26, on the working tree at commit 8d70068, printed "3764 passed" and "Total coverage: 97.33%". -->
<!-- source: pyproject.toml (fail_under = 80); .github/workflows/ci.yml (jobs lint-unit, integration; on pull_request and push to main); .github/workflows/path-guard.yml (on pull_request to main) -->

---

# Limits

- **Synthetic ERP data**: the anomalies are injected by a seeded generator; detection results do not carry over to real records
- **The GNN is worse than the GBDT** (AUPRC -0.025, CI below 0); the stored scores come from the GBDT
- **Scores partly in-sample**: 68% of stored anomaly scores were fitted on
- **The KG comparison shows reachability**, not better retrieval; the live KG sample has 20 questions
- **Small benchmark**: 80 numeric questions; the system-baseline gap (+0.013) is within noise
- **AtlasKV is not run yet**
- **One free LLM provider** (NVIDIA build API, free tier); a local model (Ollama) is a future option
- **Local-only demo**: the server binds 127.0.0.1; nothing is deployed

<!-- source: evaluation/rdl/results.md (-0.025, CI; 68% of 149286) -->
<!-- source: evaluation/kg/results.md (live sample size 20; AtlasKV not run) -->
<!-- source: evaluation/core/results.md (n=80; +0.013, CI -0.075 to +0.100) -->
<!-- source: README.md (intro: the local mode is a future option) -->

---

# Demo: how to run it

```bash
docker compose up -d                            # PostgreSQL + Qdrant
uv run --env-file .env python -m orchestrator   # API on 127.0.0.1:8000
uv run streamlit run frontend/fallback/app.py --server.address 127.0.0.1
```

- Open `http://127.0.0.1:8501` and try the example questions
- No key or data yet? Start the mock API instead: `uv run uvicorn orchestrator.mock_server:app --port 8000`
- First-time setup (dependency groups, data, database, index, knowledge graph): the repository README, "Run it from scratch"

<!-- source: README.md ("Quick start"; "Run it from scratch", step 5 "API and dashboard"). -->

---

# Demo: the dashboard

![w:900](img/dashboard-answer.png)

<!-- Screenshot: the dashboard answering one of its example questions on this machine, with the cited 10-K passage. -->
