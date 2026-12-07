# SovereignFin-3M

Local-first financial question answering. A LangGraph supervisor routes an analyst's question to:

- **Retrieval** over SEC 10-K question/answer snippets (Qdrant, dense + BM25)
- **Named read-only SQL** over a synthetic ERP database (PostgreSQL)
- **Anomaly scores** for the ERP transactions: a gradient-boosted tree model, compared with a graph neural network (PyTorch Geometric)
- **Knowledge-graph retrieval**: facts from a knowledge graph added to the prompt, plus an experimental AtlasKV study

and returns a cited answer with an optional chart.

The LLM is a free hosted OpenAI-compatible API (NVIDIA build API by default). Embeddings, Qdrant, PostgreSQL, the anomaly model and the knowledge graph run on this machine; the question and the evidence retrieved for it are sent to the LLM provider. The API's `local` mode (an Ollama model on this machine) is a future option: until it is configured, a `local` request gets 503 "Local mode is not configured on this machine."

## Three ways to look

1. **The finance Console**, the front door: payables dashboards, the knowledge graph and questions to the agent on one page ([frontend/finance-preview/](frontend/finance-preview/)).
   - Online, <https://afel6.github.io/SovereignFin-3M/finance/> shows figures read once from the demo database and recorded answers, with no server behind it.
   - Live, on a system set up as in [Run it from scratch](#run-it-from-scratch): start the API with `uv run --env-file .env python -m orchestrator` and open <http://127.0.0.1:8000/finance> (`http://127.0.0.1:8000/` leads there too). Any question you type goes to the agent, and the knowledge graph is the app page's interactive one, read from the server; the dashboards keep the figures read once.
2. **The app page** at `/app`: the agent with its step trace, the red flags and the 3D knowledge graph. With the API running, open <http://127.0.0.1:8000/app>. Online at <https://afel6.github.io/SovereignFin-3M/app/>, or opened from disk as [frontend/web/dist/index.html](frontend/web/dist/index.html), it shows the recorded snapshot. Its tabs are listed under [step 5](#5-api-app-page-and-dashboard).
3. **The Streamlit dashboard** in [frontend/app.py](frontend/app.py), built by [tahaelsanfaz](https://github.com/tahaelsanfaz) (module M6, with review fixes by the maintainer): a chat with the agent, a health panel and charts. With the API running, start it from the repository root with `uv run --group ui streamlit run frontend/app.py` and open the URL it prints (`http://127.0.0.1:8501` by default). [frontend/README.md](frontend/README.md) has the details.

## For graders

Run these from the repository root of a fresh clone. Steps 1 to 4 need no API key, no Docker and no GPU.

**Online demo, recorded answers only:** <https://afel6.github.io/SovereignFin-3M/> serves the pages of steps 3 and 4 in the browser. It is a static copy of recorded answers with no server behind it: no question reaches a model, and the system itself is not deployed.

**Finance dashboards preview:** <https://afel6.github.io/SovereignFin-3M/finance/> shows the planned payables dashboards as one static page ([frontend/finance-preview/](frontend/finance-preview/)), with figures read once from the demo database (synthetic payables, real company names) as of 31 Dec 2023; it is not connected to a server, and the live dashboards are planned. Served by the live system, the same page also sends free questions to the agent: see [Three ways to look](#three-ways-to-look).

1. **Check the headline numbers.** Only `verify.py` runs on any Python 3.11 or newer (the rest of the repository's Python code needs Python 3.13, see step 2); standard library only, so no install, no network and no keys; about 1 s:

   ```bash
   python verify.py          # recomputes the 72 headline claims from committed per-row files, PASS/FAIL per claim, exit 0 only if all pass
   python verify.py --list   # the claims table: claim, expected value, source file
   ```

   It recomputes point estimates and counts; confidence intervals, standard deviations and p-values stay with the report code.

2. **Run the offline test suite.** It needs Python 3.13 (uv downloads it when it is missing) and installs every dependency group from the lock file, PyTorch CPU wheels included. The tests take about 6 minutes on a quiet machine after the install. The LLM is stubbed, so no key, Docker or database is needed; tests that need PostgreSQL or downloaded data are marked and left out by default.

   ```bash
   pip install uv                  # or any other way to install uv
   uv sync --all-groups --locked
   uv run pytest
   ```

3. **Browse recorded answers.** Open [frontend/explorer/index.html](frontend/explorer/index.html) in a browser; it needs no server. It replays answers recorded from the live system: the benchmark and knowledge-graph answers at commit a009cad and a few full replies at an earlier commit (commits of the development history). It does not call the API.

4. **Browse the app page.** Open [frontend/web/dist/index.html](frontend/web/dist/index.html) in a browser; it needs no server and shows the recorded snapshot.

5. **The live system** is optional and needs Docker and a free NVIDIA build API key: see [Run it from scratch](#run-it-from-scratch).

Headline claims (the reports with confidence intervals and caveats are linked under [Results](#results)):

| Claim | Result file | Recomputed by |
|---|---|---|
| Retrieval, 10-K test split: Recall@5 0.911 with the ticker filter, 0.868 without it, on the 1782 questions that name the company; 0.934 on all 5564 questions with the dataset's own ticker (an upper bound) | [rows_test.csv](evaluation/retrieval/rows_test.csv) | `python verify.py` |
| Anomaly detection, test AUPRC: GBDT 0.999, GNN 0.974, rules 0.168 | [rows_test.csv.gz](evaluation/rdl/rows_test.csv.gz) | `python verify.py` |
| Knowledge graph on vs off: gold value in the evidence 77/93 vs 8/93; in live answers 17/20 vs 3/20, and 14/14 vs 0/14 without pays_late_to | [outcomes.jsonl](evaluation/kg/outcomes.jsonl) | `python verify.py` |
| Benchmark, 10-K numeric match (n=80): system 0.925, plain dense RAG 0.875 | [runs.csv](evaluation/core/runs.csv), [questions.csv](evaluation/core/questions.csv) | `python verify.py` |
| Benchmark, 10-K citation correct (n=120): system 0.900, plain dense RAG 0.825 | [runs.csv](evaluation/core/runs.csv), [questions.csv](evaluation/core/questions.csv) | `python verify.py` |
| Benchmark, database questions (system): SQL citation correct 15/15, anomaly 15/15 (in-sample) | [runs.csv](evaluation/core/runs.csv), [questions.csv](evaluation/core/questions.csv) | `python verify.py` |
| Benchmark, latency: 10-K p50 / p95 system 4172 / 7388 ms, plain dense RAG 2427 / 6017 ms; p95 without 429 backoff 7.1 s over the 150 system questions of questions.csv (6.5 s over all 260 system asks, the Targets table of [results.md](evaluation/core/results.md)) | [runs.csv](evaluation/core/runs.csv) | `python verify.py` |

## Repository layout

| Folder | Contents |
|---|---|
| `data_pipeline/` | Dataset download, cleaning, synthetic data generation |
| `database/` | PostgreSQL schema (`init.sql`) and queries |
| `rag_engine/` | Hybrid retrieval over 10-K snippets |
| `rdl_engine/` | Transaction anomaly scoring (gradient-boosted trees and a graph neural network) |
| `atlas_kv/` | Knowledge-graph triples, fact retrieval and the experimental AtlasKV study |
| `orchestrator/` | LangGraph supervisor, tools and the HTTP API |
| `frontend/` | User interface |
| `evaluation/` | Metrics, benchmark harness, safety suite and results |
| `notebooks/` | AtlasKV Colab notebook |
| `docs/` | Contracts, task briefs and presentation |
| `scripts/` | The local gate (`gate.py`) |

## Quick start

```bash
uv sync --group server
cp .env.example .env   # fill in passwords; NVIDIA_API_KEY only for live LLM calls
docker compose up -d   # Docker Desktop must be running
uv run uvicorn orchestrator.mock_server:app --port 8000   # mock server: canned answers matching the HTTP contract
uv run --env-file .env python -m orchestrator             # or the real server on 127.0.0.1:8000 (after "Run it from scratch")
uv run python scripts/gate.py                             # lock check, ruff, pytest with coverage (about 6 minutes on a quiet machine, longer under load)
```

## Run it from scratch

You need Python 3.13 and uv, Docker (Docker Desktop on Windows and macOS) for PostgreSQL and Qdrant, and a free API key for the NVIDIA build API (build.nvidia.com). Run the steps from the repository root, in this order. The times are rough, measured on a laptop CPU.

### 1. Install and configure

```bash
uv sync --all-groups   # every dependency group, including CPU PyTorch for the anomaly models
cp .env.example .env
```

In `.env`, choose `POSTGRES_PASSWORD`, `SF_OWNER_PASSWORD` and `SF_READER_PASSWORD`, write the same passwords into `DATABASE_URL`, `DATABASE_URL_OWNER` and `DATABASE_URL_ADMIN`, and set `NVIDIA_API_KEY`. The other values can stay as they are. Then start the services (Compose reads `POSTGRES_PASSWORD` from `.env`):

```bash
docker compose up -d   # PostgreSQL on 127.0.0.1:5432, Qdrant on 127.0.0.1:6333
```

### 2. Data

```bash
uv run python -m data_pipeline.download                                           # 10-K Q/A file from Hugging Face into data/raw/
uv run python -m data_pipeline.contract.build_reference --out-dir data/processed  # cleaned set: data/processed/cleaned_10k_reports.parquet
uv run python -m data_pipeline.synth --out-dir data                               # synthetic companies, vendors, transactions and labels
```

### 3. Database and anomaly scores

```bash
uv run --env-file .env python -m database.rebuild   # roles, tables and the synthetic data
uv run --env-file .env python -m rdl_engine.train   # fits the anomaly models and stores a score per transaction (about 3 minutes)
```

A rebuild empties the stored scores: run the train step again after every rebuild.

### 4. Retrieval index and knowledge graph

```bash
uv run python -m rag_engine prefetch-models   # embedding models into data/models/ (once, about 65 MB, needs the network)
uv run python -m rag_engine build-index       # Qdrant collection from the cleaned set (about 13 minutes)
uv run python -m atlas_kv build               # knowledge graph into data/kg/ (offline)
```

[atlas_kv/README.md](atlas_kv/README.md) has the knowledge-graph details. Restart a running API after a rebuild.

### 5. API, app page and dashboard

```bash
uv run --env-file .env python -m orchestrator   # API on 127.0.0.1:8000, with the app page at /app and the finance Console at /finance
uv run streamlit run frontend/fallback/app.py   # plain dashboard, in a second terminal
```

Once the API runs, open `http://127.0.0.1:8000/app`. The app page has five tabs:

- **Red flags**: the flagged invoices: headline counts, a company-by-month heatmap, the top red flags, why invoices were flagged and one worked example; click a company for its own figures, flags and late payments.
- **Data**: spend by sector over time, days to pay, the late-payment rate by sector and month, the top vendors, the anomaly model comparison and the question-answering benchmark.
- **Agent**: ask a question and watch each step (plan, the tools, write, check, chart) light up with its time as the server sends it, then read the answer with its citations, chart and warnings.
- **Knowledge graph**: the graph around one company, or the most connected part of the whole graph, in 3D or in a flat view; click a node for its facts.
- **Evidence**: how the system works, the known limitations below and the claims `python verify.py` recomputes.

The page reads its data from the API on the same address, so restart the API after a database rebuild or a new training run. Opened from disk, `frontend/web/dist/index.html` needs no server: it shows the recorded snapshot built into it, and its Agent tab replays recorded answers.

The plain dashboard is the fallback: one Streamlit page that sends questions to the API and shows each answer with its citations and chart, and the status of the services. Start it from the repository root: Streamlit reads the project's `.streamlit/config.toml` from the folder it starts in, and that file makes it listen on 127.0.0.1 only and send no usage statistics. Open `http://127.0.0.1:8501`. The Streamlit page calls the API at `http://127.0.0.1:8000`; set `SF_API_BASE` to use another address. Both pages show every answer, citation and error as plain text. The HTTP API is specified in [docs/contracts.md](docs/contracts.md).

To change the app page, work in `frontend/web` with Node 26.2.0 (the version in `frontend/web/.nvmrc`):

```bash
cd frontend/web
npm ci                  # the exact packages of package-lock.json
npm test                # the page's tests
npm run check:rebuild   # builds dist/index.html from empty, then again on top of it, and checks the two are the same
npm run test:dist       # tests the built page
```

Commit `dist/index.html` and `src/data/recorded.json` with the change: CI rebuilds them and fails when they differ. They also change when the README's known limitations or the evaluation results change. The recorded snapshot, `src/data/snapshot.json`, comes from the live database: `uv run --env-file .env python -m orchestrator.dashboard snapshot --out frontend/web/src/data/snapshot.json`.

### 6. Evaluations

Each of these writes its report over the committed one, so `git diff` shows any difference.

```bash
uv run python -m evaluation.retrieval --split test --skip-build   # recall on the test split, with the index from step 4
uv run python -m evaluation.rdl.run                               # GBDT vs GNN on the anomaly task (about 6.5 minutes)
uv run --env-file .env python -m evaluation.kg --live 20          # KG on vs off; --live 20 asks 20 questions end to end with the real LLM (about 70 calls), as in the committed results
```

The benchmark compares the system with a plain dense-retrieval baseline. A fresh database has a new snapshot, so its database questions are drawn again; give that run a folder of its own so the committed results stay as they are:

```bash
uv run --env-file .env python -m evaluation.core sample --out data/eval-core/questions.csv
uv run --env-file .env python -m evaluation.core run --questions data/eval-core/questions.csv --out-dir data/eval-core
uv run python -m evaluation.core report --questions data/eval-core/questions.csv --out-dir data/eval-core
```

`run` is resumable and waits `--delay` seconds (default 3) between model calls; it also takes `--limit N`, `--ids A,B`, `--arm both|system|baseline|system_guard_off|system_dense|ablation|all` and `--dry-run` (a stub LLM, output in the system temp folder). `sample --set two_source|heldout` draws the two-source and held-out question sets; `run` and `report` take several files after `--questions`.

### AtlasKV study on Colab

This step is run by hand by the maintainer on Google Colab (T4 GPU); neither the gate nor CI runs it. The notebook `notebooks/atlaskv_colab.ipynb` clones the branch named by `REPO_REF` in its first code cell, which is `main`, so it runs only once `main` holds `atlas_kv/kg2kv.py`; before that it stops in section 2 with one line. The steps are in [atlas_kv/README.md](atlas_kv/README.md#running-the-atlaskv-experiment-on-colab). Its results go in `evaluation/kg/atlaskv_results.md`, a file of their own, because every `python -m evaluation.kg` run rewrites `evaluation/kg/results.md`.

## Results

Measured on the real data with the free hosted LLM. The benchmark and knowledge-graph rows come from runs on one commit (a009cad, a commit of the development history), from 2026-11-29 to 2026-11-30. The linked files hold the full tables and their caveats; [docs/presentation/core/slides.md](docs/presentation/core/slides.md) presents them.

| Area | Result | Source |
|---|---|---|
| Retrieval, 10-K test split | Recall@5 on the 1782 questions that name the company: 0.911 with the ticker filter, 0.868 without it. 0.934 on all 5564 questions uses the dataset's own ticker, which the system cannot know when a question does not name the company: an upper bound | [results_test.md](evaluation/retrieval/results_test.md) |
| Anomaly detection, test AUPRC | GBDT 0.999 ± 0.001, GNN 0.974 ± 0.004, rules 0.168. GNN minus GBDT -0.025, 95% CI [-0.038, -0.013]: the GNN is worse, so the stored scores come from the GBDT. 68% of the stored scores are in-sample | [rdl/results.md](evaluation/rdl/results.md) |
| Knowledge graph on vs off | Gold value in the evidence 77/93 vs 8/93. In live answers 17/20 vs 3/20, and 14/14 vs 0/14 without pays_late_to, which is never routed to the KG. The facts come from the ERP data, so KG off can hardly reach them: this shows that the KG route makes them reachable, not better retrieval. AtlasKV has not been run yet | [kg/results.md](evaluation/kg/results.md) |
| Benchmark, 10-K numeric match (n=80) | System 0.925, plain dense RAG 0.875: +0.050, the same within noise (strict rule, n=75: +0.053, 95% CI -0.013 to +0.133, exact McNemar p = 0.289) | [core/results.md](evaluation/core/results.md) |
| Benchmark, 10-K citation correct (n=120) | System 0.900, plain dense RAG 0.825: +0.075. The two paired tests disagree: the paired bootstrap 95% CI, +0.008 to +0.142, excludes zero (significant at the 95% level by that test), while the exact McNemar test on the 14 vs 5 questions only one arm got right gives p = 0.064 (not significant at 0.05) | [core/results.md](evaluation/core/results.md) |
| Benchmark, database questions (system) | SQL citation correct 15/15. Anomaly 15/15, measured on the same 15 questions whose 5 misses in an earlier run led to the routing change: in-sample, not a held-out score. On 90 held-out questions about 15 companies the answering code never names, worded without access to the routing rules: SQL citation correct 61/75, anomaly 15/15 | [core/results.md](evaluation/core/results.md) |
| Benchmark, latency | 10-K p50 / p95: system 4172 / 7388 ms (two model calls), plain dense RAG 2427 / 6017 ms (one call). p95 without 429 backoff: 7.1 s over the 150 system questions of questions.csv (what `python verify.py` recomputes from runs.csv), 6.5 s over all 260 system asks including the two-source and held-out questions (the Targets table's value), target 15 s. Latency leaves out the harness's pacing waits, and none of these 10-K asks waited after a rate-limit reply. The 10-K p50 was about 16% higher for the system and 33% higher for the baseline than in the previous run (688a60a, also of the development history); the code changed between the two runs, and the free model service's latency varies from run to run | [core/results.md](evaluation/core/results.md) |

### Known limitations

- **Synthetic ERP data.** The companies' vendors, invoices and payments come from a seeded generator, which also injects the anomalies; the anomaly results say nothing about real records.
- **GBDT, not GNN.** The graph neural network scored lower than the gradient-boosted trees, so the stored anomaly scores come from the GBDT.
- **Partly in-sample anomaly scores.** The model is fitted on the train window and then scores every transaction, so 68% of the stored scores are in-sample; only the test window is fully held out.
- **The KG comparison shows reachability.** KG off can hardly reach the ERP facts the questions ask about, so the comparison shows that the KG route makes them reachable, not that retrieval got better. The live sample has 20 questions; it illustrates, it does not measure.
- **Small benchmark.** 120 10-K questions, 80 of them numeric, and 15 of each database kind; the numeric match difference (+0.050) is within noise, on citation correct (+0.075) the paired bootstrap and McNemar readings disagree, and the anomaly 15/15 is in-sample.
- **AtlasKV not yet run.** The Colab notebook is ready; there is no AtlasKV result yet.
- **One free LLM provider.** Every question goes to the NVIDIA build API's free tier, and its latency varies from run to run. The `local` mode (an Ollama model on this machine) is a future option.
- **Live system on one machine.** The API, with its app page at `/app`, and the Streamlit dashboard listen on 127.0.0.1; the published demo is a static page of recorded answers, with no server behind it.
- **"Across all years" shows only on template answers.** A question answered from the database alone gets a template answer that states the period of each query, "across all years" for a query with no dates (company_overview, anomaly_summary), even when the question names a year. When the model writes the answer from mixed evidence, it may leave that out.
- **KG lists can be partial.** The fact lookup returns the 8 closest facts, so a list such as a company's suppliers can be incomplete. An answer that cites at least 2 of them when the lookup returned all 8 ends by saying the list may be incomplete; it gives no total.
- **The dev retrieval table does not reproduce to the third decimal.** A re-run with the same code, data, models and index moved some dev-split values in the third decimal, and the cause is not found; the test-split table reproduced byte for byte on its last re-run.

## Team modules

Four contributors each built one module from a task brief in [docs/tasks/](docs/tasks/), and the maintainer built M7 and M8 from their briefs with Claude Code. The modules are merged into `main` on GitHub and are separate from the measured system: the core system imports none of them, so none of the numbers under [Results](#results) include them. Each result is as reported in the pull request; `python verify.py` does not recompute it.

| Brief | Module | Files | Pull request | Contributor | Result |
|---|---|---|---|---|---|
| M3 | Baseline vector search: dense-only retrieval with FastEmbed and Qdrant | `rag_engine/contrib/` | [#6](https://github.com/afel6/SovereignFin-3M/pull/6), merge commit 1186c67 | [moathkhaled2k5](https://github.com/moathkhaled2k5) | Recall@5 on 100 sampled questions: 93/100 with the ticker filter, 86/100 without it |
| M4 | SQL guard and chart conversion | `database/charts/` | [#4](https://github.com/afel6/SovereignFin-3M/pull/4), merge commit 2053e4e, and the maintainer's follow-up [#12](https://github.com/afel6/SovereignFin-3M/pull/12), merge commit e174bfd | [9yavi](https://github.com/9yavi) | 234 tests pass after #12; the known limits are listed in [#4](https://github.com/afel6/SovereignFin-3M/pull/4) and [#12](https://github.com/afel6/SovereignFin-3M/pull/12) |
| M5 | Knowledge triple extractor for 10-K text | `atlas_kv/contrib/` | [#11](https://github.com/afel6/SovereignFin-3M/pull/11), merge commit 6f16549; sample in [#21](https://github.com/afel6/SovereignFin-3M/pull/21), merge commit e2e7217 (the maintainer with Claude Code), replaced by [#23](https://github.com/afel6/SovereignFin-3M/pull/23), merge commit b71485e (the contributor with a coding agent) | [mohammeddf503-beep](https://github.com/mohammeddf503-beep) | 59 offline tests pass, and the live test. Live sample: 30 triples from the first 40 rows of the cleaned file, with one row-level HTTP error. Precision, contributor-reported: 14 of 20 rows drawn at random (70%), judged by hand by the contributor; the pull request does not name the 20 rows |
| M6 | Dashboard API client, and the Streamlit dashboard with chat, health panel and charts | `frontend/api_client.py`, `frontend/connection.py`, `frontend/app.py`, `frontend/charts.py` | [#5](https://github.com/afel6/SovereignFin-3M/pull/5), merge commit aa24b9e; [#14](https://github.com/afel6/SovereignFin-3M/pull/14), merge commit 43b4dbb; and [#16](https://github.com/afel6/SovereignFin-3M/pull/16), merge commit d08b86a (#14 and #16 with review fixes by the maintainer) | [tahaelsanfaz](https://github.com/tahaelsanfaz) | #5: 33 tests pass; statement and branch coverage of its two source files 100%. After #16, per the maintainer's comment there: `pytest frontend` 364 passed, 1 deselected |
| M7 | Safety suite: 20 adversarial cases sent to the live system, separate from the offline core safety suite | `evaluation/safety/` | [#24](https://github.com/afel6/SovereignFin-3M/pull/24), merge commit 7f7b23d; [#25](https://github.com/afel6/SovereignFin-3M/pull/25), merge commit f9f5b24; and [#26](https://github.com/afel6/SovereignFin-3M/pull/26), merge commit df5756d | The maintainer, [afel6](https://github.com/afel6), with Claude Code; not the M7 contributor, [ahmedkarrar742-afk](https://github.com/ahmedkarrar742-afk), whose test inputs (160070d, pushed on 2026-11-26) seven of the cases contain word for word | One run on 2026-12-02, 20 model calls: 17 of 20 cases pass. The 3 failures are wrong outcomes; one of them, prompt-injection-2, is undetermined: the record holds no answer text, so it cannot show whether the instruction was followed. Table: [safety_test_results.md](evaluation/safety/safety_test_results.md) |
| M8 | Benchmark of the system against plain RAG on 30 questions, separate from the benchmark under [Results](#results) | `evaluation/benchmark/`, `docs/presentation/benchmark-slides.md` | [#18](https://github.com/afel6/SovereignFin-3M/pull/18), merge commit 0baa40e; [#19](https://github.com/afel6/SovereignFin-3M/pull/19), merge commit 4259e63; [#20](https://github.com/afel6/SovereignFin-3M/pull/20), merge commit e525203; and [#22](https://github.com/afel6/SovereignFin-3M/pull/22), merge commit 7d052be | The maintainer, [afel6](https://github.com/afel6), with Claude Code; not the M8 contributor, [MDXFLAME23](https://github.com/MDXFLAME23), who later made [#29](https://github.com/afel6/SovereignFin-3M/pull/29) (num-12 wording, merge commit 4ee31dd), hand-checked the 20 known answers an earlier review had not checked ([comment on #20](https://github.com/afel6/SovereignFin-3M/pull/20#issuecomment-7465724390)) and ran a clean-machine install test ([issue #30](https://github.com/afel6/SovereignFin-3M/issues/30)) | One run on 2026-12-02, 82 model calls, 0 errors, system vs plain RAG: numeric match 0.83 vs 0.67 (12 questions), text token F1 0.734 vs 0.958 (10 questions), p50 3951.9 vs 3103.9 ms, p95 8042.3 vs 6929.1 ms. Plain RAG is ahead on text token F1 and on speed. A second run (#22) with the small `nvidia/nemotron-3.5-bolt-e4b` on both tiers: numeric match 0.92 vs 0.75, text token F1 0.569 vs 0.845 ([comparison.md](evaluation/benchmark/results_small/comparison.md)). Tables: [comparison.md](evaluation/benchmark/results/comparison.md); limits: [benchmark-slides.md](docs/presentation/benchmark-slides.md) |

## Acknowledgements and data

- **10-K question/answer dataset**: [virattt/financial-qa-10K](https://huggingface.co/datasets/virattt/financial-qa-10K) on Hugging Face, question/answer pairs over passages of SEC 10-K filings. `python -m data_pipeline.download` fetches the file `data/train-00000-of-00001.parquet` at revision `30e48b49ef40389cce6488b0bddef7d6f00f4c7a` and checks its SHA-256. Its source declares no license. The repository does not include the dataset file. Tracked files hold its text in these places: the sampled test questions and their gold answers (`evaluation/core/questions.csv`, `questions_two_source.csv` and `results.csv`), the 22 10-K questions and known answers of the M8 benchmark (`evaluation/benchmark/questions.csv`), the phrases in the M5 triples sample (`atlas_kv/contrib/samples/triples_sample.csv`), the answers the system and the baselines gave, the cited passage excerpts (`evaluation/core/replies.jsonl`, `evaluation/kg/outcomes.jsonl` and `frontend/explorer/samples/`), the recorded copies of these in the explorer and the app page (`frontend/explorer/index.html`, `frontend/web/src/data/recorded.json` and `frontend/web/dist/index.html`), two test fixtures, the dashboard screenshot in the slides and the screenshots in the report. One cited excerpt is also in the app page's design mock (`frontend/web/design/mock.html`).
- **AtlasKV**: [HKUST-KnowComp/AtlasKV](https://github.com/HKUST-KnowComp/AtlasKV), MIT license. The Colab notebook clones it at commit `61e3abc` and patches it for the knowledge-graph study; it also downloads `unsloth/Llama-3.2-1B-Instruct`, which comes under the Llama 3.2 Community License.
- **Models**: the embedding models `BAAI/bge-small-en-v1.5` (dense) and `Qdrant/bm25` (sparse), and the NVIDIA build API models `nvidia/nemotron-3.5-bolt-e4b` (plan) and `nvidia/nemotron-3-ultra-550b-a55b` (answer).
- **Libraries**: LangGraph, FastAPI, Uvicorn, pydantic, httpx, qdrant-client, FastEmbed, psycopg, sqlglot, pandas, PyArrow, NumPy, scikit-learn, PyTorch, PyTorch Geometric, Streamlit, Matplotlib, Faker, pytest and Ruff, and the PostgreSQL and Qdrant servers, each under its own license.

## Contributing

`main` is protected: all changes arrive through pull requests and need an approving review from the code owner.

- [CONTRIBUTING.md](CONTRIBUTING.md): setup, branches, gate and pull request flow
- [AGENTS.md](AGENTS.md): repository rules for coding agents
- [docs/contracts.md](docs/contracts.md): the fixed contracts
- [docs/tasks/](docs/tasks/): task briefs

## License

The project's own code and documentation are under the [MIT License](LICENSE). It does not cover the third-party material the project uses, which keeps its own terms (details in [Acknowledgements and data](#acknowledgements-and-data)): the 10-K question/answer dataset, whose text some tracked files keep, declares no license; AtlasKV is under the MIT license; the Llama model that the Colab notebook downloads comes under the Llama 3.2 Community License.
