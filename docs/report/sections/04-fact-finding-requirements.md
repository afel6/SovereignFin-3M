# 5.4 Fact-Finding and Requirements Analysis

The IDs in this section come from the analysis catalogue, `docs/report/model/catalogue.md`.

## Fact-finding techniques used (interviews, surveys, observation, document review), with evidence

### Techniques used

| Technique | Used? | Reason |
|---|---|---|
| Interviews | No | The team had no access to practising financial analysts or auditors during the term. |
| Surveys | No | There was no defined user population to sample, so a survey would not have given valid results. |
| Observation | No | The ERP data are synthetic, so there was no real business process to watch. |
| Document review | Yes | The system's inputs are documents: the 10-K dataset, the law text and the technical documentation of the services it builds on. These can be read and checked by anyone. |

Document review was the only fact-finding technique the team used. It suits this project for two
reasons. First, the system works only from written sources, so the documents hold the facts that
decide what it can do. Second, every finding can be checked again by a reader, because each source
is public or is a file in the repository.

The technique has a clear limit. The requirements show what the documents say the users need,
not what users said. Validation with real analysts and auditors is future work.

### Procedure

1. List the sources the system depends on: data, law, models and services.
2. Read each source and note the facts that limit or shape the system.
3. Write each fact into a requirement (FR or NFR) and, where it fixes an interface, into the
   repository's contracts (`docs/contracts.md`).
4. Back each requirement with a test or a measured result where possible.

AI tools helped to find and summarise some of these documents. Each finding in the table below was
checked against its source (see 5.14).

DR-08 to DR-11 were reviewed on 2026-11-30, while this report was written. Their last column says
what each one confirms or supports, not what it led to.

### Evidence: documents reviewed

| # | Document | Source | What it told the team | Led to, or what it confirms |
|---|---|---|---|---|
| DR-01 | 10-K question/answer dataset file | https://huggingface.co/datasets/virattt/financial-qa-10K (revision 30e48b49ef40389cce6488b0bddef7d6f00f4c7a); `docs/contracts.md#raw-input` | 7,000 rows with exactly five columns: question, answer, context, ticker and filing. Each filing is labelled by year in the form "2023_10K". | FR-21, FR-10, NFR-12 |
| DR-02 | Dataset card of the same dataset | https://huggingface.co/datasets/virattt/financial-qa-10K | The card's README is empty: there is no description and no licence. | The file is downloaded and checked by SHA-256, never committed (FR-21, NFR-15). |
| DR-03 | 10-K passages in the dataset (text from companies' annual reports to the SEC) | `docs/contracts.md#text-normalization`, `docs/contracts.md#drop-rules`, `data_pipeline/contract/` | Some rows have empty fields (raw rows 1727, 1733, 2731), Cyrillic text (2253, 6471) or exact duplicates. Some text holds invisible characters (U+200B, U+00AD, U+FEFF) or leftover tags (row 5828). Tables are written with "\|". Only 1782 of the 5564 test-split questions name their company. | Fixed cleaning rules that keep 6987 rows (FR-22). The ticker filter applies only when a company is named (FR-10). Clarify is limited to database questions (FR-07). |
| DR-04 | AtlasKV paper and code | https://proceedings.iclr.cc/paper_files/paper/2026/hash/ca92ff06d973ece92cecc561757d500e-Abstract-Conference.html; https://github.com/HKUST-KnowComp/AtlasKV (commit 61e3abc) | AtlasKV adds knowledge-graph triples to a language model through trained attention heads. The published setup uses an 8-billion-parameter LLaMA model and one 48 GB GPU, which the team's laptops do not have. | The live system puts the closest graph facts into the prompt instead (FR-13, FR-25). AtlasKV became a separate notebook study (out of scope, 5.2). No GPU is needed (NFR-13). |
| DR-05 | RelBench code and documentation | https://github.com/snap-stanford/relbench | A benchmark for predictive machine learning on relational databases, with a reference graph neural network and temporal split points for validation and test. | Anomaly models trained and tested on time windows; a graph neural network compared with gradient-boosted trees (FR-24, FR-27). |
| DR-06 | NVIDIA build API documentation, "LLM APIs" | https://docs.api.nvidia.com/nim/reference/llm-apis | The hosted models share one chat-completions endpoint (POST /v1/chat/completions). The page states no rate limit. | An OpenAI-compatible client with retries, backoff and a fixed 503 reply on rate limits (FR-06, NFR-02). At most two model calls per question (NFR-03). |
| DR-07 | LangGraph documentation, "Persistence" | https://docs.langchain.com/oss/python/langgraph/persistence | Checkpointers persist a thread's graph state as checkpoints. | Per-thread memory, so a clarify answer can be merged with the next message (FR-07). |
| DR-08 | Qdrant documentation, "Hybrid Queries", and the FastEmbed model list (reviewed 2026-11-30) | https://qdrant.tech/documentation/concepts/hybrid-queries/; https://qdrant.github.io/fastembed/examples/Supported_Models/ | A dense query and a sparse query can be fused with prefetch and reciprocal rank fusion. Small embedding models run on a CPU. | Confirms the hybrid dense and BM25 retrieval (FR-10) and the embeddings computed on the user's machine (NFR-04). |
| DR-09 | PostgreSQL 16 documentation: privileges, ALTER DEFAULT PRIVILEGES and client connection defaults (reviewed 2026-11-30) | https://www.postgresql.org/docs/16/ddl-priv.html; https://www.postgresql.org/docs/16/sql-alterdefaultprivileges.html; https://www.postgresql.org/docs/16/runtime-config-client.html | A role can be granted SELECT only, also on tables created later. statement_timeout aborts a long statement. default_transaction_read_only makes new transactions read-only. | Confirms the read-only query role with its 5 s statement limit (FR-11, NFR-05, NFR-02). |
| DR-10 | Law No. 6698 on the Protection of Personal Data (KVKK), English text (reviewed 2026-11-30) | https://www.kvkk.gov.tr/Icerik/6649/Personal-Data-Protection-Law | Article 4: processing must be lawful and fair, for specified purposes, and relevant, limited and proportionate. Article 9 (amended in 2024): transfer abroad is allowed only under the conditions it sets, such as an adequacy decision for the country. Article 12: the data controller must take technical and organisational security measures. | Confirms the local-first design, where the question and its evidence are the only data that leave the machine (NFR-04), the secret protection (NFR-07) and the use of synthetic data only (NFR-15). |
| DR-11 | ACFE, "Occupational Fraud 2026: A Report to the Nations" (reviewed 2026-11-30) | https://www.acfe.com/fraud-resources/report-to-the-nations | The report's summary page states that anti-fraud controls are associated with lower fraud losses and quicker fraud detection. | Supports the red-flag views as a control aid (FR-15). The five injected anomaly kinds are the team's own design, not taken from this report. |

## Fishbone (cause-and-effect) diagram

![Fishbone diagram: why analysts cannot get fast, trustworthy answers from filings and ERP data](../diagrams/out/fishbone.png)

The effect at the head of the diagram is: **analysts cannot get fast, trustworthy answers that
combine 10-K filings with ERP records.** The causes fall into six groups. Each cause names the
reviewed document (a DR row above) that states it, or is labelled "team analysis": the team's own
reasoning, not a reviewed document. The slide "SovereignFin-3M: the problem" in the team's slides
(`docs/presentation/core/slides.md`) says three of these causes in its own words, two of them as
goals. The slides are the team's own words, so they record the same reasoning rather than prove it.

| Group | Cause | Evidence |
|---|---|---|
| Data | Filings are long and noisy (invisible characters, leftover tags, duplicates). | DR-03 |
| Data | ERP records sit apart from the filings. | Team analysis |
| Data | Many questions do not name the company. | DR-03 |
| Technology | A language model can state a figure no source holds. | Team analysis; the slides say: "A chat model alone invents figures" |
| Technology | Keyword search misses paraphrases. | Team analysis |
| Technology | Knowledge-graph methods built into the model need large GPUs. | DR-04 |
| Process | Invoice review by hand is slow, so red flags are found late. | Team analysis |
| Process | Reported figures are hard to check again. | Team analysis; the slides state it as a goal: "quote their sources, so every figure can be checked" |
| People | Analysts are rarely SQL users. | Team analysis |
| People | Reviewers face more invoices than they can check one by one. | Team analysis |
| Security and law | KVKK limits what may leave the organisation. | DR-10; the slides state the limit as a goal: "keep the databases on the analyst's machine" |
| Security and law | SQL written by a model could change or leak data. | Team analysis |
| Security and law | Questions can carry injected instructions. | Team analysis |
| Cost | Paid model APIs and GPUs exceed a student budget. | DR-04 (the GPU need); team analysis (the budget) |
| Cost | The free model tier gives no stated rate limit. | DR-06 |

Each group points to part of the design. The Data causes lead to the cleaning rules and the
company filter. The Technology causes lead to cited answers, the number check and hybrid
retrieval. The Process and People causes lead to the red-flag views and named queries. The Security
and law causes lead to the local-first design and the read-only role. The Cost causes lead to the
free model tier, CPU-only models and at most two model calls per question.

## Functional requirements

Priority uses MoSCoW: Must, Should, Could. Each requirement maps to one use case of 5.6.

| ID | Requirement: the system shall | Use case | Priority | Source |
|---|---|---|---|---|
| FR-01 | Accept a question of 1 to 2000 characters, a mode ("cloud" or "local") and an optional thread id of at most 64 characters from [A-Za-z0-9_-]. | UC-01 | Must | docs/contracts.md#ask-request |
| FR-02 | Refuse a question that the safety screen classes as SQL injection, prompt injection or data exfiltration, or that the plan marks harmful, before any tool runs. | UC-01 | Must | orchestrator/safety.py |
| FR-03 | Return one of four outcomes (answered, not_found, refused, clarify); an answered reply has at least one citation, and each citation names its source (rag, sql, anomaly or kg) and holds at most 500 characters of evidence. | UC-01 | Must | docs/contracts.md#ask-response |
| FR-04 | Add a chart (bar, line, pie or table, at most 500 rows) when the evidence holds rows that can be charted, else return no chart. | UC-01 | Should | docs/contracts.md#chart-spec |
| FR-05 | Send each answering step (plan, rag, sql, anomaly, kg, write, check, chart) as it starts and ends, with its status and time, and end the stream with exactly one answer or error event. | UC-01 | Should | docs/contracts.md#ask-stream |
| FR-06 | Reply to a failure with one fixed message that names the failing part (LLM, Qdrant or PostgreSQL) and never shows a key, a stack trace or the submitted input. | UC-01 | Must | docs/contracts.md#modes-and-errors |
| FR-07 | Ask the user to name the company when a company overview or vendor payments question names none, and answer the merged question when the next message on the same thread names it. | UC-02 | Must | orchestrator/routing.py |
| FR-08 | Choose the tools by joining the LLM plan with keyword rules; a knowledge-graph route also runs 10-K retrieval, and a question no rule or plan routes goes to 10-K retrieval. | UC-03 | Must | orchestrator/routing.py |
| FR-09 | Drop the SQL and anomaly tools when the question names a year outside the database years (2022 to 2023), and answer not_found when no tool is left, when the question names a company the evidence does not hold, or when it names a year outside 2021 to 2024 that no evidence holds. | UC-03 | Must | orchestrator/routing.py |
| FR-10 | Search the 10-K passages with dense and BM25 retrieval fused by reciprocal rank, filtered to the companies the question names, and return the top 5. | UC-04 | Must | docs/contracts.md#rag-engine-api |
| FR-11 | Read the ERP database only through five named, parameterised queries (company_overview, vendor_payments, late_payments, top_transactions, anomaly_summary) under a read-only role. | UC-04 | Must | docs/contracts.md#named-queries |
| FR-12 | Return the stored anomaly scores of the highest-scoring transactions, with their reasons, for one company or for all companies. | UC-04 | Must | docs/contracts.md#rdl-engine-api |
| FR-13 | Look up the 8 knowledge-graph facts closest to the question and say that such a list may be incomplete. | UC-04 | Should | docs/contracts.md#knowledge-api |
| FR-14 | Check the draft answer: refuse a draft that leaks a secret, remove links and citation labels the evidence does not hold, drop sentences whose numbers the cited evidence does not support, and answer not_found when nothing verified is left. | UC-05 | Must | orchestrator/guard_out.py |
| FR-15 | Show the flagged invoices (score of at least 0.5): headline counts, a company-by-month heatmap, the top flags, the count per reason kind, the train, validation and test windows, and one worked example. | UC-06 | Must | docs/contracts.md#dashboard-shapes |
| FR-16 | Show one company's figures, its 10 top flagged invoices, its late payments and its vendors; answer "Unknown company" for a ticker that is not listed. | UC-07 | Should | docs/contracts.md#dashboard-api |
| FR-17 | Show spend by sector and month, days to pay in 5-day buckets, the late-payment rate by sector and month, and the top 100 vendors. | UC-08 | Should | docs/contracts.md#dashboard-queries |
| FR-18 | Show the knowledge graph around one company, or its most connected part, in a 3D or a flat view, with the facts of a selected node. | UC-09 | Could | docs/contracts.md#dashboard-shapes |
| FR-19 | Recompute the 72 headline claims from committed per-row files and print PASS or FAIL per claim, exiting 0 only if all pass. | UC-10 | Must | verify.py |
| FR-20 | Open the recorded answers and the app page from disk, with no server and no API call. | UC-10 | Must | frontend/explorer/index.html, frontend/web/dist/index.html |
| FR-21 | Download the 10-K question/answer file at a pinned revision and stop when its SHA-256 differs from the pinned value. | UC-11 | Must | docs/contracts.md#raw-input |
| FR-22 | Clean the 10-K file by a fixed text normalisation and three drop rules, keep 6987 rows and log every dropped row with its reason. | UC-11 | Must | docs/contracts.md#drop-rules |
| FR-23 | Generate the synthetic ERP data (companies, vendors, transactions, with injected anomalies) and load it into PostgreSQL. | UC-11 | Must | data_pipeline/synth/, database/rebuild.py |
| FR-24 | Train the gradient-boosted tree model on the train window and store one score with its reasons per transaction, never replacing a score from newer data. | UC-11 | Must | docs/contracts.md#anomaly-scores-table |
| FR-25 | Build the passage index in Qdrant from the cleaned 10-K data, and the knowledge-graph files from the generated ERP files and the company reference list. | UC-11 | Must | rag_engine/, atlas_kv/ |
| FR-26 | Report the status of the LLM, Qdrant and PostgreSQL as up or down, and the system as ok or degraded. | UC-12 | Should | docs/contracts.md#health-endpoint |
| FR-27 | Run the retrieval, anomaly (gradient-boosted trees against a graph neural network and rules), knowledge-graph and benchmark evaluations and write each report over the committed one. | UC-13 | Should | evaluation/ |

## Non-functional requirements

Each requirement has a measurable target, the result measured in the repository and the file that
holds the evidence.

| ID | Category | Requirement | Measurable target | Measured result | Evidence |
|---|---|---|---|---|---|
| NFR-01 | Performance | Answers come fast enough for interactive use. | /ask p95 at most 15 s on the reference laptop, without 429 backoff. | 7.1 s over the 150 system questions of questions.csv; 6.5 s over all 260 system asks. | docs/contracts.md#timeouts; 7.1 s: evaluation/core/runs.csv, recomputed by verify.py claim core.system.p95_excl_429_s; 6.5 s: evaluation/core/results.md |
| NFR-02 | Reliability | No request waits without limit. | /ask ends within 90 s; LLM 20 s per attempt with at most 2 retries (1 s, then 4 s backoff); Qdrant 5 s; PostgreSQL statement timeout 5 s. | Limits set in code and on the database role. | docs/contracts.md#timeouts, docs/contracts.md#database-roles |
| NFR-03 | Efficiency and cost | Each question costs few model calls on a free tier. | At most 2 LLM calls per question (plan, answer), plus at most one JSON repair and one resend of an empty reply; 1 call when only SQL or anomaly scores answer. | Template answers for SQL-only and anomaly-only routes make no second call. | docs/contracts.md#timeouts, orchestrator/answer.py |
| NFR-04 | Privacy (local-first) | Data stay on the machine except what the LLM needs. | Embeddings, Qdrant, PostgreSQL, the anomaly model and the knowledge graph run locally; only the question and its evidence go to the LLM provider; every service listens on 127.0.0.1; the API refuses to start when DATABASE_URL or QDRANT_URL is not a loopback address. | Ports published on 127.0.0.1 only; start-up check in place. | README.md, docker-compose.yml, orchestrator/startup.py |
| NFR-05 | Security (data integrity) | Questions can never change the data. | Query-time code connects as sf_reader with SELECT grants only and read-only transactions; SQL runs only by name with bound parameters; 0 write statements at query time. | Role and grants created by the schema script. | docs/contracts.md#database-roles, docs/contracts.md#named-queries, database/init.sql |
| NFR-06 | Security (input limits) | Oversized, malformed or foreign requests are rejected first. | Body over 32 KiB gives 413; a field out of range gives 422 without echoing input; a Host other than 127.0.0.1 or localhost gives 400. | Checked before any other step. | docs/contracts.md#ask-request, docs/contracts.md#host-check |
| NFR-07 | Security (secrets) | Keys never leave their store. | 0 key values in any reply or log line; a draft that would leak a secret ends as refused; keys only in the git-ignored .env. | Log handlers redact secrets; CI scans for key-shaped strings. | docs/contracts.md#modes-and-errors, orchestrator/safety.py, .env.example |
| NFR-08 | Safety | Hostile and trick questions get the expected outcome. | 100% of the 23 cases of the core safety suite (8 categories) pass. | All pass in the offline suite. The separate live M7 run passed 17 of 20 cases (5.12). | orchestrator/tests/data/core_safety_cases.jsonl, orchestrator/tests/test_safety_core.py |
| NFR-09 | Accuracy | Answers and retrieval are right often enough to be useful. | Strict numeric match on 10-K questions at least 0.6; retrieval Recall@5 at least 0.80 with the ticker filter (team targets). | 0.920 strict numeric match; Recall@5 0.911 on the 1782 test questions that name the company. | evaluation/core/results.md, evaluation/retrieval/results_test.md |
| NFR-10 | Security (display) | Server text cannot run as code in a page. | Every string from the server is shown as plain text, never as HTML or Markdown, and no link in it is clickable. | Rule applies to the app page, the dashboard and the recorded pages. | docs/contracts.md#ask-response |
| NFR-11 | Maintainability | The code stays testable without outside services. | The offline suite passes with no key, Docker or database; coverage of the measured packages at least 80% (the gate's limit); ruff lint and format clean. | 5724 tests passed, 0 failed, coverage 97.61 %, in a fresh clone of the main branch at commit 43b4dbb on 2026-12-01 (`uv run python scripts/gate.py`). | pyproject.toml, scripts/gate.py |
| NFR-12 | Verifiability | Any reader can recompute the headline numbers. | `python verify.py` checks 72 claims in about 1 s with the standard library only; the dataset is pinned by revision and SHA-256. | 72 of 72 PASS on Python 3.11 to 3.14. | verify.py, README.md |
| NFR-13 | Portability | The system runs on an ordinary laptop. | No GPU needed (CPU PyTorch); Windows-safe code; verify.py runs on Windows and Ubuntu under Python 3.11 and 3.13 in CI. | Fresh-clone run on Windows passed. | README.md, AGENTS.md, .github/workflows/ci.yml |
| NFR-14 | Usability and accessibility | The app page works for more users and screens. | Reduced-motion setting turns off all animation; one-column layout below 600 px width; graph labels at a contrast of at least 4.5:1 in light and dark themes. | Checked by the page's tests. | frontend/web/src/styles/app.css, frontend/web/src/lib/motion.ts, frontend/web/src/tabs/graph/GraphFlat.test.tsx |
| NFR-15 | Legal (KVKK, licences) | The project processes no real personal data. | 0 real personal records in the repository: the ERP data are synthetic; the 10-K dataset file, which declares no licence, is downloaded, not committed. | Synthetic generator with a fixed seed. | README.md, data_pipeline/synth/ |
| NFR-16 | Availability | A failed part is named, not hidden. | /health shows "degraded" and the failed component "down"; /ask returns the fixed 503 message for that component; the app page falls back to its recorded snapshot. | Fixed messages per component. | docs/contracts.md#health-endpoint, docs/contracts.md#modes-and-errors |
