# 5.2 Problem Definition, Scope and Stakeholders

The IDs in this section (SH-n, FR-nn, NFR-nn, UC-nn) come from the analysis catalogue,
`docs/report/model/catalogue.md`.

## Problem statement and objectives

### Problem statement

Financial analysts and internal auditors work from two kinds of source. The first is public: the
annual 10-K reports that listed US companies file with the SEC. These reports are long, and the
figures an analyst needs sit in a few sentences or table rows among many pages. The second is
internal: the ERP records of vendors, invoices and payments. Those records sit in a database that
an analyst can rarely query without SQL.

Three problems follow.

1. **Answers are slow to find.** One question can need a passage from a filing and a set of
   rows from the ERP database. No single tool searches both.
2. **General chatbots are not trustworthy here.** A language model can answer in fluent text,
   but it may state a figure that no source holds and give no way to check it. A model that writes
   its own SQL could also change or leak data.
3. **Data protection limits cloud tools.** Invoice and payment records can hold personal data.
   In Turkey, Law No. 6698 on the Protection of Personal Data (KVKK) requires processing that is
   limited and proportionate to its purpose (Article 4). It sets conditions on transfers abroad
   (Article 9) and requires security measures (Article 12). Sending a whole database to a hosted
   AI service does not fit these rules.

Suspicious invoices add a fourth need. Duplicate invoices, payments split under an approval limit
and sudden amount spikes hide among many normal payments. Checking every invoice by hand does
not scale.

SovereignFin-3M addresses these problems with a local-first question-answering system. A
supervisor routes each question to retrieval over 10-K passages, named read-only SQL over the ERP
database, stored anomaly scores and a knowledge graph. It then returns an answer that cites its
evidence. Only the question and the evidence chosen for it go to the hosted language model.
Everything else runs on the user's machine.

### Objectives

Each objective has a measurable target. The requirements that carry it are listed in 5.4.

| # | Objective | Measurable target | Requirements |
|---|---|---|---|
| O1 | Answer questions over 10-K text and ERP data in one place, with a source for every answer. | Every answered reply has at least one citation. | FR-03, FR-08, FR-10 to FR-13 |
| O2 | Never state a figure that the evidence does not hold. | Sentences with unsupported numbers are removed; strict numeric match on 10-K questions at least 0.6. | FR-14, NFR-09 |
| O3 | Keep the data on the user's machine. | The question and its evidence are the only data that leave the machine; all services listen on 127.0.0.1. | NFR-04, NFR-15 |
| O4 | Rank invoices by anomaly risk, with reasons, better than fixed rules. | Test AUPRC of the stored model above the rule baseline (measured 0.999 against 0.168, on synthetic data). | FR-12, FR-15, FR-24 |
| O5 | Reply fast enough for interactive use. | /ask p95 at most 15 s, without rate-limit backoff. | NFR-01, NFR-02 |
| O6 | Let any reader recompute the headline numbers. | `python verify.py` checks 72 claims in about 1 s with no install. | FR-19, NFR-12 |

## Project scope (in scope / out of scope)

### In scope

- Questions in English about the companies in the 10-K question/answer dataset (6987 cleaned rows)
  and about a synthetic ERP database of those companies' vendors, invoices and payments (UC-01,
  UC-02).
- Hybrid retrieval over 10-K passages, five named read-only SQL queries, stored anomaly scores and
  knowledge-graph facts as the evidence sources (UC-03, UC-04).
- An answer check that removes unsupported numbers, links and citations (UC-05).
- Anomaly scoring of every transaction by a gradient-boosted tree model, with a graph neural network
  evaluated against it (UC-11, UC-13).
- An app page with five tabs (Red flags, Data, Agent, Knowledge graph, Evidence), a plain Streamlit
  dashboard as a fallback, and a page of recorded answers (UC-06 to UC-10).
- One documented command per build step, from a fresh clone to a running API (UC-11), and a health
  endpoint (UC-12).
- Evaluations of retrieval, anomaly detection, the knowledge graph and the whole system against a
  plain dense-retrieval baseline, with a script that recomputes the headline claims (UC-10, UC-13).

### Out of scope

| Item | Reason |
|---|---|
| Real company ERP data and connectors to ERP products | Real records hold personal and confidential data (KVKK). The project uses a seeded synthetic generator instead. |
| User accounts, log-in and roles | The system runs for one user on one machine and listens on 127.0.0.1 only. |
| Writing to the ERP data | Every question is read-only by design (NFR-05). |
| Hosting on a server or in the cloud | Local-first is a core objective (O3). The live system runs on one machine and is not deployed; the public GitHub Pages site is a static copy of recorded answers with no server behind it (5.7). |
| A local language model ("local" mode) | Planned as a future option. Until it is configured, a "local" request gets 503 "Local mode is not configured on this machine." |
| Serving scores from the graph neural network | It scored lower than the gradient-boosted trees, so it stays an evaluated alternative. |
| AtlasKV inside the live system | Its training needs a large GPU. It is a separate notebook study and has not been run yet. |
| Live download of new filings from SEC EDGAR | The system answers from the pinned 10-K dataset only. |
| Languages other than English | The cleaning step drops rows with Cyrillic text; prompts and checks are written for English. |
| Investment advice or trading | The system reports what its sources say; it makes no recommendation. |

## Stakeholder list and analysis

### Stakeholder list

| ID | Stakeholder | Type | Role in the system |
|---|---|---|---|
| SH-1 | Financial analysts | External, target user | Ask questions about listed companies and their suppliers; read the answers and dashboards. |
| SH-2 | Internal auditors and risk reviewers | External, target user | Review the invoices the anomaly model flags and the companies behind them. |
| SH-3 | Adopting organisation (data controller) | External, owner | Would run the system on its own ERP data, approve its use and answer for the data under KVKK. |
| SH-4 | Vendors and payees in the ERP data (data subjects) | External, affected | Their invoices and payments are the records being processed; in this project the records are synthetic. |
| SH-5 | Project team (maintainer and contributors) | Internal, builder | Analyses, designs, builds, tests and documents the system. |
| SH-6 | Course instructor (assessor) | External, evaluator | Grades the report, slides, video and working application against the course brief. |
| SH-7 | LLM service provider (NVIDIA build API) | External, supplier | Receives each question and its evidence, returns the plan and the draft answer; sets rate limits and terms. |
| SH-8 | Data and open-source providers | External, supplier | The 10-K dataset publisher on Hugging Face, the AtlasKV authors and the maintainers of the libraries and servers used. |
| SH-9 | Personal Data Protection Authority (KVKK) | External, regulator | Enforces Law No. 6698 on personal data in Turkey. |

SH-1 and SH-2 are target user groups. No practising analyst or auditor was consulted (see 5.4), so
their needs below come from the documents the team reviewed.

### Stakeholder analysis

| ID | Interest in the system | Influence | Main needs | Requirements that serve them |
|---|---|---|---|---|
| SH-1 | High: the system answers their daily questions. | Low: they use the system but do not set its scope. | Fast answers they can check; one place for filings and ERP data. | FR-01 to FR-05, FR-08, FR-10, NFR-01, NFR-09 |
| SH-2 | High: the red flags decide where they look first. | Low | Ranked flags with reasons; a company view; no invented figures. | FR-12, FR-15, FR-16, FR-14 |
| SH-3 | High: it carries the cost, the benefit and the legal duty. | High: it decides whether the system runs on its data. | Data stay in-house; read-only access; low running cost. | NFR-04, NFR-05, NFR-03, NFR-15 |
| SH-4 | Low: they rarely know the system exists. | Low directly, but protected by law. | Their records processed only as needed and kept secure. | NFR-04, NFR-07, NFR-15 |
| SH-5 | High: they build and defend the work. | High: they make the design choices. | Clear contracts, offline tests, reproducible results. | NFR-11, NFR-12, NFR-13 |
| SH-6 | High: the system is graded against the brief. | High: sets the requirements and the grade. | Every brief item present; a working application; verifiable results. | FR-19, FR-20, NFR-12 |
| SH-7 | Low: one of many API users. | High: it can change models, limits or terms. | Use within its rate limits and terms. | NFR-02, NFR-03 |
| SH-8 | Low | Low: licences and releases are already fixed. | Credit and licence terms respected; dataset file not redistributed. | FR-21, NFR-15 |
| SH-9 | Low: no real personal data are processed yet. | High: it can fine or stop processing. | KVKK principles met before any real data are used. | NFR-04, NFR-07, NFR-15 |

### Power/interest grid

| | Low interest | High interest |
|---|---|---|
| **High power** | Keep satisfied: SH-7 LLM service provider, SH-9 KVKK Authority | Manage closely: SH-3 Adopting organisation, SH-5 Project team, SH-6 Course instructor |
| **Low power** | Monitor: SH-4 Vendors and payees, SH-8 Data and open-source providers | Keep informed: SH-1 Financial analysts, SH-2 Risk reviewers |

The two "manage closely" groups outside the team, SH-3 and SH-6, shape the scope most: SH-3
through the privacy and cost limits, SH-6 through the brief. The "keep satisfied" group sets hard
limits that the design must respect: the provider's rate limits (NVIDIA build API free tier) and the
KVKK rules on transfers abroad. The target users in "keep informed" drive the functional
requirements, so their needs come first in the use cases of 5.6.
