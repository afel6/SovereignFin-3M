# 5.10 Feasibility Analysis

This section asks whether the system can be used, built, run lawfully, finished on time and paid for. Schedule and
economic figures are copied by script from `docs/report/calc/out/` (`schedule.md`, `cocomo.md`, `summary.md`);
each measured product result names the file or command it comes from. Each part ends with a verdict.

## Operational feasibility

**Who uses it and how it fits their work.** Financial analysts (SH-1) and risk reviewers (SH-2) ask questions in
plain English and need no SQL, so the fishbone cause "Analysts are rarely SQL users" (5.4) is removed rather
than trained away. Every answered reply cites the passages, rows or scores it used (FR-03), so a user can check an
answer before relying on it. Reviewers get the red-flag views and the company page (FR-15, FR-16), and recorded
answers open from disk with no server (FR-20), which also serves evaluators (ACT-4).

**Who runs it.** A system operator (ACT-3) prepares the data, models and indexes with the documented commands
(UC-11; README, "Run it from scratch") and starts the services with `docker compose`. Startup checks run before
the API loads, `/health` reports the system as ok or degraded and names the failed component (FR-26, NFR-16), and
a failure gives one fixed message that names the failing part, never a stack trace or a key (FR-06). Each
question uses at most two LLM calls, the plan and the answer, plus at most one JSON repair and one resend of an
empty reply, and only one call when SQL rows or anomaly scores alone answer it (NFR-03); this keeps the free tier
usable.

**Conditions and limits.**

- The anomaly flags support review; they do not replace it. The value case assumes that analysts still review
  every flag (5.11, attribution 0.5).
- One PC serves one small team (the reference organisation in 5.11 has 5 analysts); more users need
  more hardware.
- The free LLM tier states no rate limit (5.4, DR-06). When the provider refuses or fails, the user gets the fixed
  reply for the LLM and can ask again later.
- The fit with users is judged from the use cases (5.6), not measured: fact-finding was document review only (5.4)
  and no trial with working analysts has been run.

**Verdict: feasible** for a small analyst and audit team, provided one person operates the services and reviewers
keep checking every flag.

## Technical feasibility

The system is built and runs, so technical feasibility rests on measurements rather than on a plan:

| Check | Result | Source |
|---|---|---|
| Headline claims recomputed from committed per-row files | all 72 claims pass | `python verify.py`, run on 2026-12-01 in a fresh clone of the main branch at commit 43b4dbb |
| Offline test suite (LLM stubbed; no key, Docker or database) | 5724 passed, 156 deselected (the `integration` and `needs_data` markers), 0 failed; coverage 97.61 % | the test step of `uv run python scripts/gate.py`, run on 2026-12-01 in a fresh clone of the main branch at commit 43b4dbb |
| 95th-percentile answer time without rate-limit backoff, 150 system questions (target at most 15 s, NFR-01) | 7.1 s | claim `core.system.p95_excl_429_s`, `evaluation/core/runs.csv`, recomputed by `python verify.py` |
| Strict numeric match on 10-K questions (target at least 0.6, NFR-09) | 0.920 | `evaluation/core/results.md`, table "Targets" |

The stack needs no GPU: PyTorch runs on the CPU and every service fits one ordinary PC (NFR-13). The code runs on
Windows and Linux, and CI runs the same gate as the local `scripts/gate.py`.

Technical risks that remain:

- **One free hosted LLM provider.** Its latency varies from run to run, and its model ids changed during the
  project (the first default ids returned HTTP 410, `cocomo.md`, driver VIRT). The client is OpenAI-compatible,
  so another provider is a configuration change; the local LLM mode is defined in the API contract but not yet
  configured or evaluated.
- **Synthetic and small evaluation data.** The ERP data are synthetic, and the core benchmark has 120 10-K questions
  and 15 of each database kind (5.3); the separate M8 benchmark has 30 questions and one run with each of two strong models (5.12). `evaluation/core/results.md` lists the answers that were wrong, among them
  several held-out questions about unpaid invoices.

**Verdict: feasible.** The system exists, meets its measured targets on the core benchmark and runs from the documented
commands; the main risk is the dependence on one hosted LLM provider.

## Legal feasibility

The law that applies is the Turkish Law No. 6698 on the Protection of Personal Data (KVKK) [32],
published in the Official Gazette on 7 April 2016, No. 29677. Supplier and payee records in an ERP system can hold
personal data, for example the names and bank details of sole traders.

**As delivered, the project processes no personal data.** The ERP data are synthetic, made by the project's own
generator for 69 synthetic companies (NFR-15). The 10-K passages come from companies' public annual
reports. The 10-K question/answer file declares no licence (5.4, DR-02), so it is downloaded at a pinned revision
and checked by SHA-256, never committed or redistributed (FR-21). The repository's own code is published under the
MIT licence (`LICENSE`).

**An organisation that adopts the system with real records** becomes the data controller (SH-3). The duties below
are the articles of the law text the team reviewed; the design supports them, but it does not meet them by itself.

| KVKK article | What it requires | How the design supports it | What the adopting organisation must still do |
|---|---|---|---|
| Article 4, general principles | Processing that is lawful and fair, accurate and up to date, for specified, explicit and legitimate purposes, and relevant, limited and proportionate to them | Only named read-only queries run; only the question and its selected evidence leave the PC (NFR-04, NFR-05) | Define the purpose (financial analysis, fraud review) and keep the data to it |
| Article 5, conditions for processing | Explicit consent, or one of the listed conditions, such as processing that is needed for a contract | None: this is a legal decision | Choose and record the legal basis for supplier and payee records |
| Article 9, transfer abroad (amended on 2 March 2024) | A condition of Article 5 or 6 plus an adequacy decision for the country; without one, an appropriate safeguard listed in the article | Evidence sent to the hosted LLM is limited to what one question needs; the local LLM mode in the contract keeps it on the PC | For a provider outside Türkiye, have a transfer basis under Article 9, or configure the local LLM mode before real personal data are used |
| Article 10, duty to inform | Telling data subjects who the controller is, the purpose, the recipients and the legal basis | None | Inform vendors and payees (SH-4) |
| Article 12, data security | Technical and organisational measures against unlawful processing and access | Read-only database role, services bound to 127.0.0.1, keys only in the git-ignored `.env`, secrets redacted from replies and logs (NFR-05 to NFR-07, 5.8) | Control access to the PC and its backups |
| Article 16, Data Controllers' Registry | Registering before processing starts, unless the Board grants an exemption | None | Register, or confirm the exemption |

**Verdict: feasible as delivered**, because no personal data are processed. **For real ERP data it is feasible on
conditions:** a recorded legal basis, informed data subjects, registration, and an Article 9 basis for the hosted
LLM provider or the local LLM mode. The adopting organisation's legal adviser should confirm these before go-live;
this section is a feasibility check, not legal advice.

## Schedule feasibility

The PERT analysis in 5.5 gives the answer. The critical path A → C → H → M1 → N → P → R → S → T → U takes 11.433 of the
12 working days to the deadline at the end of 6 December. Its variance comes from the planned report
activities only (σ = 0.3921 days), so z = 1.445 and the probability of finishing on time is 92.6 %.
Milestone M1, "system complete", was reached on 30 November, so the working software, the deliverable with the
most work, no longer carries schedule risk. The figure is conservative, because the report work started on the
evening before the network starts it.

COCOMO 81 gives a very different schedule: 6.84 months with about 2.59 people on the
function-point size. COCOMO models a conventional team without AI tools; the real schedule of 13
calendar days was kept because the team worked in parallel with AI coding agents. The COCOMO schedule driver is
rated Very Low (multiplier 1.23) for that reason. For this project the PERT network, built from the real git
dates, is the schedule that counts; the COCOMO figure prices the work for a conventional team in 5.11.

Remaining risks: the critical chain runs to the last day, the screenshots and video (Q) have 0.500 days of
slack, and the last two activities (names and matrix approval, individual submission) depend on every member.

**Verdict: feasible**, with a 92.6 % chance of finishing by the deadline.

## Economic feasibility

The economic case is priced for an adopting organisation, the reference organisation of 5.11, whose
69 companies are the synthetic ERP data; it is not the student project's own spending. Over
5 years at a discount rate of 0.0934:

| Measure | Value | Basis |
|---|---|---|
| NPV, base case | 83,242 USD | development cost from the function-point size; 2 fraud cases a year (team estimate) |
| ROI (undiscounted) / on present values | 50.5 % / 26.0 % | base case |
| Payback | 2.97 years | base case |
| Fraud cases a year for NPV = 0 (break-even) | 1.39 | other inputs unchanged |
| NPV with benefits 30 % lower | -37,690 USD | stress case (team estimate) |
| NPV with the cost of the measured code size | -650,138 USD | stress case: KLOC (b) instead of KLOC (a) |

The base case is positive, but it rests on two estimates. Below 1.39 fraud cases a year the NPV turns negative,
and every row of the sensitivity table in 5.11 with benefits at 70 % or with the measured cost basis is negative.
The development cost (200,868 USD) prices the COCOMO effort of a conventional team without AI tools; it is
not what this project spent. Apart from maintenance (30,130 USD a year, a share of 0.15 of the
development cost), the running costs are small: the LLM API costs 194.40 USD a year even at the paid
fallback price, and electricity 150.01 USD a year. All steps and assumptions are in 5.11.

**Verdict: feasible in the base case, but marginal.** The case holds only if the system helps avoid more than
1.39 fraud cases a year and the build costs about what the function-point size predicts. A pilot that measures
the analyst time saved and the flags confirmed as fraud should come before a full roll-out.
