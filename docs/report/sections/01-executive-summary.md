# 5.1 Executive Summary

## The problem, the proposed solution, the expected value and the main results, on one page.

**The problem.** Financial analysts and internal auditors answer questions from two kinds of source: the
10-K annual reports that US companies file with the SEC, and the ERP records of vendors, invoices and
payments, which an analyst can rarely query without SQL. No single tool searches both. A general chatbot
can state a figure that no source holds, and the Turkish data protection law (KVKK, Law No. 6698) limits
what personal data may be sent to a hosted AI service. Checking every invoice for fraud by hand does not
scale (5.2, 5.4).

**The proposed solution.** SovereignFin-3M is a local-first question-answering system. A fixed
supervisor graph screens each question and routes it to four tools: hybrid retrieval (dense vectors and
BM25) over 6987 cleaned 10-K question-and-answer snippets of 69 companies, named read-only SQL over a
synthetic ERP database for the same 69 companies, stored anomaly scores from a gradient-boosted tree
model, and a knowledge graph. The answer cites its evidence; a sentence whose figures the evidence does
not hold is removed, and the system says "not found" rather than guess. Only the question and its
selected evidence go to the hosted language model; the databases, indexes and models stay on the user's
machine (5.7, 5.8). The weighted decision matrix ranks this hybrid first, 4.00, against rules-only BI
3.70, a fully hosted cloud 3.55 and one LLM over whole documents 2.35 (5.9).

**The expected value.** For a reference organisation of 5 analysts built on the synthetic ERP data (a
team estimate), the base case over 5 years gives an NPV of 83,242 USD at a discount rate of 9.34 % (a published cost of capital for
software firms), an ROI of 50.5 % and a payback of 2.97 years (5.11). It rests on team estimates, so the limits stand beside it: the
base case assumes 2 fraud cases avoided a year and the NPV is zero at 1.39 cases a year; with benefits 30 % lower the NPV
is -37,690 USD; with the development cost of the measured code size it is -650,138 USD. That development
cost, 200,868 USD, prices the intermediate COCOMO effort of 17.73 person-months for a conventional team. The real
project took 13 calendar days because the team worked with AI coding agents (5.5). Every assumption is
marked in 5.11 as a team estimate or with its source.

**The main results.**

| Result | Value | Source |
|---|---|---|
| Size and effort | 138.32 adjusted function points; 17.73 person-months by intermediate COCOMO, which models a conventional team without AI tools | `calc/out/fpa.md`, `cocomo.md` (5.5) |
| Schedule | Critical path 11.433 of 12 working days; P(finish by 6 Dec) = 92.6 %, for the real schedule worked with AI coding agents | `calc/out/schedule.md` (5.5) |
| Cited 10-K answers | Strict numeric match 0.920 on the core benchmark (target at least 0.6) | `evaluation/core/results.md` |
| Response time | p95 without rate-limit backoff 7.1 s over the 150 core questions and 6.5 s over all 260 system questions (target at most 15 s) | 7.1 s: `evaluation/core/runs.csv`, claim `core.system.p95_excl_429_s` of `python verify.py`; 6.5 s: `evaluation/core/results.md` |
| Retrieval | Recall@5 0.911 with the company filter, 0.868 without, on 1782 test questions that name the company | `evaluation/retrieval/results_test.md` |
| Anomaly ranking | Test AUPRC 0.999 for the gradient-boosted trees against 0.168 for fixed rules, on anomalies injected into the synthetic data | `evaluation/rdl/results.md` |
| Recomputed claims | `python verify.py`: 72 of 72 claims pass (2026-12-01, commit 43b4dbb) | command output |
| Tests | 5724 passed, 0 failed, coverage 97.61 % (`uv run python scripts/gate.py` in a fresh clone of the main branch, 2026-12-01, commit 43b4dbb) | 5.12 |

The ERP data and its anomalies are synthetic, so the anomaly results do not carry over to real records,
and the money benefits are estimates that a pilot should measure (5.10, 5.11).
