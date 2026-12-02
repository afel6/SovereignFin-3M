# 5.3 Academic Literature Review

This section reviews the research SovereignFin-3M builds on, the products that already serve its users, and
what the system does differently. It is a narrative review grouped by the six technical areas of the system,
not a systematic review. Each paper's record was resolved by its DOI through the Crossref API and doi.org, or,
for the papers whose official page gives no DOI (those of NeurIPS 2017 and 2020, ICML 2024 and ICLR 2023 and
2026), through the official NeurIPS, ICML and ICLR proceedings and conference pages. A paper was kept only when
it was published in a peer-reviewed journal or conference, bears on a component of the system, and its record
resolved on 30 November 2026 (on 1 December 2026 for the DOIs of the NeurIPS 2022 and 2023 papers) with the
title, authors, venue and year given in 5.15. Preprints that exist only on arXiv were not used. The record of
each check (identifier, HTTP status, metadata as returned, date) is in `docs/report/refs/proof.md`. The IDs
FR-nn and NFR-nn come from the analysis catalogue, `docs/report/model/catalogue.md`. Measured results are quoted from
the result files named beside them.

## At least 8 peer-reviewed academic sources (journal or conference papers)

The review uses 19 peer-reviewed sources: 16 conference papers and 3 journal articles.

| Theme | Sources | Where it shows in SovereignFin-3M |
|---|---|---|
| Retrieval-augmented generation; dense and sparse retrieval | [1]–[5] | 10-K passage search: dense and BM25 retrieval fused by reciprocal rank (FR-10) |
| Financial question answering over reports and tables | [6], [7] | the 10-K question answering task and its numeric checks (FR-14) |
| Text-to-SQL and safe database access | [8], [9] | five named, read-only queries instead of model-written SQL (FR-11, NFR-05) |
| Tabular and graph anomaly and fraud detection | [10]–[14] | gradient-boosted trees against a graph neural network; stored scores (FR-12, FR-24) |
| Knowledge graphs with large language models (LLMs) | [15], [16] | knowledge-graph fact lookup (FR-13) and the AtlasKV study |
| LLM agents, tool routing and grounding | [17]–[19] | plan plus keyword routing (FR-08) and the answer check (FR-14) |

### Retrieval-augmented generation and dense and sparse retrieval

Lewis et al. [1] define retrieval-augmented generation (RAG): a pre-trained sequence-to-sequence model (parametric
memory) paired with a dense vector index of Wikipedia read by a pre-trained neural retriever (non-parametric
memory). They name giving provenance for a model's decisions and updating its knowledge as open problems for
models without such memory. Karpukhin et al. [2] show that a dual-encoder dense retriever beats a strong Lucene
BM25 system by 9% to 19% absolute in top-20 passage retrieval accuracy on open-domain question answering
datasets. Robertson and Zaragoza [3] set out the probabilistic relevance framework behind BM25 term weighting.
Cormack et al. [4] propose reciprocal rank fusion (RRF), a simple way to merge several rankings, and report that
it outperforms Condorcet fusion and individual rank-learning methods. Xiao et al. [5] release the BGE family of
text embedding models, with English models alongside the Chinese ones.

**Relation to SovereignFin-3M.** The system follows the RAG pattern of [1] at answer time, without fine-tuning: it
retrieves 10-K passages and hands them to the LLM, and it meets the provenance problem with explicit citations,
since an answered reply carries at least one citation that names its source (FR-03). The retrieval engine
(`rag_engine/api.py`) runs a dense branch with `BAAI/bge-small-en-v1.5`, an English model of the BGE family [5],
and a BM25 branch [3] in Qdrant, and merges them with RRF [4] (FR-10). On this corpus the measured result differs
from [2]. On the 1,782 test-split questions that name the company (ticker filter on), dense retrieval alone had a
Recall@5 0.030 lower than BM25 alone (95% bootstrap interval −0.047 to −0.014), while the fused ranking was
0.042 higher than dense alone (+0.029 to +0.055) and reached 0.911 (`evaluation/retrieval/intervals_test.md`). On
these questions, the fused ranking retrieved better than the dense-only retrieval of [1] and [2].

### Financial question answering over reports and tables

Chen et al. [6] (FinQA) start from the sheer volume of financial statements, which makes a business's financials
hard for people to access and analyse, and build a dataset of question and answer pairs over financial reports,
written by financial experts. They note that finance adds complex numerical reasoning and heterogeneous
representations to the task, and find that large pre-trained models fall far short of expert humans at complex
multi-step numerical reasoning. Zhu et al. [7] (TAT-QA) extract samples from real financial reports to build a question answering
dataset over mixed tables and text, where the answer usually needs numerical reasoning such as addition,
subtraction, multiplication, division or counting.

**Relation to SovereignFin-3M.** Both papers describe the problem the system addresses, analysts asking questions
over a large body of filings, and both put numbers at the centre of what makes it hard. SovereignFin-3M uses
neither dataset and does not do multi-step arithmetic: its 10-K data are question and answer pairs over passages
of SEC 10-K filings (see 5.4). It takes from [6] and [7] that numbers are where an answer most needs checking. The
answer check drops every sentence whose numbers the cited evidence does not support (FR-14), and the benchmark
scores numeric questions with its own numeric-match measure: on 80 numeric 10-K questions the system scored
0.925 and a plain dense RAG baseline 0.875, a difference within noise (`evaluation/core/results.md`).

### Text-to-SQL and safe database access

Yu et al. [8] (Spider) define cross-domain text-to-SQL with 10,181 questions and 5,693 unique complex SQL queries
on 200 databases covering 138 domains; train and test sets hold different databases, so a model must generalise to
new queries and schemas. Pedro et al. [9] study prompt-to-SQL (P2SQL) injection in web applications where an LLM,
through middleware such as LangChain or LlamaIndex, turns user prompts into SQL. They evaluate seven LLMs, find
P2SQL vulnerabilities in five real-world applications, conclude that such applications are highly susceptible,
and propose four defences that extend LangChain.

**Relation to SovereignFin-3M.** The system deliberately does not generate SQL. The LLM's plan may only name one of
five fixed queries (company_overview, vendor_payments, late_payments, top_transactions, anomaly_summary) and
typed settings such as dates and a row limit, checked by the plan schema (`orchestrator/schemas.py`). The query
text is fixed in the repository and every value is passed as a parameter (`database/queries.py`). The queries run
as the database role `sf_reader`, which has SELECT grants only, read-only transactions by default and a 5 s
statement timeout (`database/init.sql`), on a connection set to read-only (FR-11, NFR-05). The attack path of
[9], model-written SQL reaching the database, therefore does not exist in the measured system. The price is
coverage: a question that none of the five queries answers gets no database evidence. On 75 held-out database
questions, the SQL citation was correct for 61 (`evaluation/core/results.md`). A separate contributor module,
`database/charts/sql_guard.py`, parses a chart query with sqlglot and refuses one that does more than read; the
measured system does not import it.

### Tabular and graph anomaly and fraud detection

Ke et al. [10] present LightGBM, a gradient-boosted decision tree (GBDT) system aimed at the cost of scanning
every data instance to find split points when data are large and features many. Grinsztajn et al. [11] benchmark
deep learning and tree-based models on 45 tabular datasets and find that tree-based models remain state of the
art on medium-sized data (about 10,000 samples), even without counting their speed. Hamilton et al. [12] present
GraphSAGE, an inductive framework that uses node features to build node embeddings, so it generalises to nodes not
seen in training. Liu et al. [13] (PC-GNN) note that graph neural network (GNN) fraud detectors can fare poorly
when the labels are heavily skewed, as is common in financial fraud, and counter this with a label-balanced
sampler for nodes and edges and a neighbourhood sampler. Fey et al. [14] argue that data in relational databases,
tables linked by primary and foreign keys, should be learned from as graphs, instead of being joined and
aggregated by hand into one training table.

**Relation to SovereignFin-3M.** The anomaly engine (`rdl_engine/`) puts these papers to a test on the system's
own data. It trains scikit-learn's `HistGradientBoostingClassifier`, a histogram GBDT whose documentation says it
is inspired by LightGBM [10], on per-transaction features, and a heterogeneous GraphSAGE network [12] (`HeteroConv`
over `SAGEConv` layers, `rdl_engine/gnn.py`) on a graph built from the ERP tables, in the spirit of [14]. Anomalies
are rare, the skewed-label setting of [13]: the test split has a base rate of 0.015. The models are compared by
the area under the precision-recall curve (AUPRC).
On the test window the GBDT reached AUPRC 0.999 ± 0.001 and the GNN 0.974 ± 0.004; the GNN minus GBDT difference
was −0.025 (95% CI −0.038 to −0.013), so the stored anomaly scores come from the GBDT (FR-24)
(`evaluation/rdl/results.md`). This agrees with [11]. The ERP data are synthetic, with anomalies injected by the
generator, so the result says nothing about real records, and 68% of the stored scores are in-sample.

### Knowledge graphs with large language models

Pan et al. [15] lay out a roadmap with three frameworks: KG-enhanced LLMs, which use knowledge graphs (KGs) in
pre-training or inference; LLM-augmented KGs, which use LLMs for KG tasks such as construction and question
answering; and synergised LLMs and KGs. Huang et al. [16] (AtlasKV) argue that RAG at very large knowledge scale
adds inference latency through expensive searches and long contexts. They integrate KG triples into the LLM
through its own attention mechanism instead (KG2KV and HiKVP), augmenting LLMs with billion-scale KGs in less than
20 GB of GPU memory, with no external retriever.

**Relation to SovereignFin-3M.** In the terms of [15], the system is a KG-enhanced LLM at inference time. The
`atlas_kv/` module builds triples mainly from the ERP data (which vendors supply a company, which ones it pays
late, which companies share a vendor), plus each company's sector, embeds them with the retrieval embedding model, and the knowledge-graph route adds the 8 facts closest to the question to the
prompt (FR-13). With the route on, the gold value was in the evidence for 77 of 93 questions, against 8 of 93
with it off, and live answers were right for 17 of 20, against 3 of 20 (`evaluation/kg/results.md`). The facts
come from the ERP data, which the route-off system can hardly reach, so this shows that the route makes them
reachable, not that retrieval improved; the 20 live questions illustrate rather than measure. For [16], the
repository exports the triples in AtlasKV's key-value format (`atlas_kv/kg2kv.py`) and holds a Colab notebook for
the study, but AtlasKV has not been run yet, so there is no result to report.

### LLM agents, tool routing and grounding

Yao et al. [17] (ReAct) let an LLM interleave reasoning traces with actions, such as calls to a simple Wikipedia
API, and report on question answering (HotpotQA) and fact verification (FEVER) that this overcomes the
hallucination and error propagation of chain-of-thought reasoning. Schick et al. [18] (Toolformer) train a model to
decide which APIs to call, when to call them and what arguments to pass. Ji et al. [19] survey hallucination in
natural language generation: generated text that is unintended, which degrades a system and fails its users in
many real-world settings.

**Relation to SovereignFin-3M.** The system uses tools as [17] and [18] do, but within fixed bounds. Its LangGraph
graph is fixed: one plan call returns a schema-checked plan, with routes drawn only from rag, sql, anomaly and kg
and at most one of the five query names, and the plan is joined with keyword rules (FR-08). The chosen tools run
once, in parallel, and one draft call writes the answer, so the model cannot loop or call a tool outside the list;
the plan and the draft are the only LLM calls, repeated only after a failed or invalid reply. Against the risk
that [19] surveys, the answer check (`orchestrator/guard_out.py`, FR-14) refuses a draft that leaks a secret,
removes links and citation labels the evidence does not hold, and drops sentences whose numbers the cited evidence
does not support. The 95th-percentile latency without rate-limit backoff was 7.1 s over the 150 system questions
of the benchmark (`evaluation/core/runs.csv`, recomputed by `python verify.py`), against a 15 s target.

## Review of existing solutions and products on the market

The products below serve the same users (financial analysts, auditors and finance teams) or offer the same kind of
help (an AI assistant over business data). Each description follows the product's official website, read on
30 November 2026 (the visible text of the SAP page on 1 December 2026); the phrases relied on are recorded in
`docs/report/refs/proof.md`. The review describes what each
product says it does; it does not test the products.

| Product | Kind | What it does, according to its official website |
|---|---|---|
| AlphaSense [20] | Financial research assistant | A market intelligence and search platform that uses AI to find company insights, market data and research across more than 500 million documents. |
| Hebbia [21] | Financial research assistant | An AI platform built for finance, used by asset managers, investment banks, law firms and Fortune 500 companies, that brings documents and financial data together in one place. |
| Kensho, an S&P Global company [22] | Financial data retrieval | AI infrastructure, machine learning and language-processing building blocks and data retrieval solutions for business and finance, including an LLM-ready API and the Kensho Extract capability. |
| MindBridge [23] | AI audit and anomaly detection | Financial anomaly detection at scale: it analyses every transaction in an organisation's financial data, shows what looks unusual and why, and ranks activity by transaction risk scores. |
| DataSnipper [24] | AI audit and finance automation | An agentic platform for audit and finance whose AI agents handle audit and finance testing while the team stays in control. |
| SAP Joule [25] | Generic copilot for enterprise software | AI assistants that coordinate AI agents and execute complex workflows across the business; the page's description adds that they help organisations analyse data, automate workflows and support decisions across business domains. |
| ChatGPT [26] | Generic copilot | A general-purpose assistant that answers questions and analyses information; its overview lists chatting with spreadsheets and PDFs and connecting to internal work files. |

The research assistants (AlphaSense, Hebbia, Kensho) work over documents and market data at a scale far beyond a
student project. The audit tools (MindBridge, DataSnipper) work over transactions and audit evidence, and
MindBridge's transaction risk scores are the closest market counterpart to the system's anomaly scores. The
generic copilots (SAP Joule, ChatGPT) are general-purpose assistants for many kinds of business work.

## What your solution does differently

SovereignFin-3M is a university prototype, not a rival to these products in breadth or polish. What it does
differently is how it treats data, evidence and its own claims:

1. **Local-first data handling (NFR-04).** The 10-K passage index (Qdrant), the ERP database (PostgreSQL), the
   embedding models, the anomaly model and the knowledge graph all run on the user's machine, and every service
   listens on 127.0.0.1 only. Only the question and the evidence retrieved for it go to the hosted LLM (the NVIDIA
   build API by default). A fully local LLM mode is a planned option; until it is configured, a local-mode request
   gets a 503 reply.
2. **One question, filings and ERP data together, with citations.** One question can be routed to 10-K retrieval
   and to the ERP database at once (FR-08), and an answered reply cites the passages and database rows it used
   (FR-03). On 20 questions that need both sources, the system had both parts right and cited in 16 (95% CI 0.584
   to 0.919); the dense RAG baseline, which has no route to the database, had none (`evaluation/core/results.md`).
3. **Read-only database access by construction (FR-11, NFR-05).** The model never writes SQL: it can only pick one
   of five named, parameterised queries, run under a role that can only read, with a 5 s statement timeout.
4. **An answer check grounded in the evidence (FR-14).** A sentence whose numbers the cited evidence does not
   support is dropped, and when nothing verified is left the reply is not_found instead of an unsupported answer.
5. **Anomaly scores chosen by a measured comparison (FR-12, FR-24).** The stored scores, each with its reasons, come
   from the model that won a head-to-head test with confidence intervals (GBDT over GNN), on synthetic data.
6. **Measured, recomputable claims (FR-19, NFR-12).** `python verify.py` recomputes the 72 headline claims from
   committed per-row files with the Python standard library alone, in about a second. The 10-K and two-source
   benchmarks compare the system with a plain dense RAG baseline on the same questions and report their caveats
   (the database questions have no baseline, as the baseline cannot query the database): on 120 10-K questions the
   citation was correct for 0.900 of system answers against 0.825 for the baseline, a difference the paired
   bootstrap interval finds significant at the 95% level and the exact McNemar test does not (p = 0.064)
   (`evaluation/core/results.md`).

These differences come with limits that the comparison must keep in view: the ERP data are synthetic, the core
benchmark is small (120 10-K questions and 15 of each database kind), every question goes to one free hosted LLM
provider, and the live system runs on one machine only (the public site replays recorded answers, 5.7). In the separate
M8 benchmark (5.12) the system is ahead on numeric match, and plain RAG on text token F1 and latency.
