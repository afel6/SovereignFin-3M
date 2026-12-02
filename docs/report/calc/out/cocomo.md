# COCOMO 81 effort estimate

Mode: semi-detached. team estimate: the team knew Python but not financial question answering, retrieval, LLM orchestration or anomaly models, and the interfaces were fixed in advance by docs/contracts.md under a hard deadline; that mix sits between organic (familiar work, flexible requirements) and embedded (tight hardware or regulatory coupling)

Formulas: E = a × KLOC^b (person-months), TDEV = c × E^d (months), staff = E / TDEV.

## Size

KLOC (a) = AFP × SLOC per FP / 1000 = 138.32 × 24 / 1000 = 3.320

KLOC (b) = measured SLOC / 1000 = 9.674. 9674 SLOC in 98 files at commit 96bede0 (measured: uv run --no-sync python -m docs.report.calc.sloc --commit 96bede0); not counted: evaluation/ (benchmark harness), verify.py, verify_rules.py, scripts/, docs/, every tests/ folder, test_*.py, conftest.py, and the JavaScript of frontend/web.

## Basic COCOMO

### Basic COCOMO, size a: AFP × SLOC per FP (KLOC = 3.320)

E = a × KLOC^b = 3.0 × 3.320^1.12 = 11.50 person-months

TDEV = c × E^d = 2.5 × 11.50^0.35 = 5.88 months

Staff = E / TDEV = 11.50 / 5.88 = 1.96 people

### Basic COCOMO, size b: measured SLOC (KLOC = 9.674)

E = a × KLOC^b = 3.0 × 9.674^1.12 = 38.11 person-months

TDEV = c × E^d = 2.5 × 38.11^0.35 = 8.94 months

Staff = E / TDEV = 38.11 / 8.94 = 4.26 people

## Intermediate COCOMO cost drivers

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

### Intermediate COCOMO, size a: AFP × SLOC per FP

Nominal E = a × KLOC^b = 3.0 × 3.320^1.12 = 11.50 PM

E = nominal × EAF = 11.50 × 1.5412 = 17.73 person-months

TDEV = 2.5 × 17.73^0.35 = 6.84 months; staff = 17.73 / 6.84 = 2.59 people

### Intermediate COCOMO, size b: measured SLOC

Nominal E = a × KLOC^b = 3.0 × 9.674^1.12 = 38.11 PM

E = nominal × EAF = 38.11 × 1.5412 = 58.73 person-months

TDEV = 2.5 × 58.73^0.35 = 10.40 months; staff = 58.73 / 10.40 = 5.65 people

## Reading

COCOMO 81 models a conventional team without AI coding tools. The real schedule (schedule.md) is far shorter because the team worked in parallel with AI coding agents; the estimate is the effort such a team would need, and it prices the development cost in value.md.
