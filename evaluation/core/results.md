# Core benchmark: system, ablations and dense baseline

## Method

- system: full system: hybrid search, company filter, planner, knowledge graph, answer check.
- baseline: dense search with no company filter, no planner, no knowledge graph, no answer check, one model call.
- system_guard_off: full system with the answer check off.
- system_dense: full system with dense search instead of hybrid search.
- Question seed 20261125; questions: 260 (tenk 120, sql 15, anomaly 15, two_source 20, heldout_sql 75, heldout_anomaly 15).
- Models: nvidia/nemotron-3-ultra-550b-a55b, nvidia/nemotron-3.5-bolt-e4b. Code versions: a009cad.
- Runs started 2026-11-29T15:21:40Z to 2026-11-30T00:51:19Z.
- Model attempts: 1246, of which rate limited: 191.
- Asks that ended in an error (latest row per ask): none.
- Progress, done/planned per arm: system 260/260; baseline 140/140; system_guard_off 120/120; system_dense 120/120.
- Latency excludes the harness's own pacing waits.

## 10-K questions

| arm | n | numeric n | numeric match | lenient match | scale-blind | hedged | cite present | cite correct | cite precision | not found | wrong | F1 text | F1 all | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| system | 120 | 75 | 0.920 | 0.925 | 0.933 | 0/75 | 0.925 | 0.900 | 0.720 | 0.075 | 2 | 0.568 | 0.397 | 4172 | 7388 |
| baseline | 120 | 75 | 0.867 | 0.875 | 0.880 | 0/75 | 0.908 | 0.825 | 0.773 | 0.092 | 3 | 0.556 | 0.370 | 2427 | 6017 |
| system_guard_off | 120 | 75 | 0.947 | 0.950 | 0.960 | 0/75 | 0.950 | 0.925 | 0.721 | 0.050 | 2 | 0.572 | 0.405 | 4973 | 10638 |
| system_dense | 120 | 75 | 0.920 | 0.925 | 0.933 | 0/75 | 0.908 | 0.867 | 0.707 | 0.092 | 1 | 0.523 | 0.376 | 4707 | 10393 |

## Factors

Cells show numeric match / cite correct on 10-K questions.

| retrieval | answer check on | answer check off |
|---|---|---|
| hybrid search + company filter | 0.920 / 0.900 | 0.947 / 0.925 |
| dense search + company filter | 0.920 / 0.867 | not run |
| dense RAG baseline (dense search with no company filter, no planner, no knowledge graph, no answer check, one model call) | - | 0.867 / 0.825 |

## Paired comparisons on 10-K questions

| comparison | metric | diff | 95% CI | n | only first right / only second right | McNemar p | verdict |
|---|---|---|---|---|---|---|---|
| system minus baseline | numeric_match | +0.053 | -0.013 to +0.133 | 75 | 6 / 2 | 0.289 | not significant |
| system minus baseline | citation_correct | +0.075 | +0.008 to +0.142 | 120 | 14 / 5 | 0.064 | significant at the 95% level |
| system minus system_guard_off | numeric_match | -0.027 | -0.067 to +0.000 | 75 | 0 / 2 | 0.500 | not significant |
| system minus system_guard_off | citation_correct | -0.025 | -0.058 to +0.000 | 120 | 0 / 3 | 0.250 | not significant |
| system minus system_dense | numeric_match | +0.000 | -0.040 to +0.040 | 75 | 1 / 1 | 1.000 | not significant |
| system minus system_dense | citation_correct | +0.033 | -0.008 to +0.075 | 120 | 5 / 1 | 0.219 | not significant |

## Scoring rules and changed rows

Strict match: the 10-K gold number must appear in the answer within 1% and the answer must not hedge; a number inside a date or a code (an invoice number, a form name) does not count. Citation correct: the answer cites at least one gold id; cite precision is cited gold ids over all cited ids.

Lenient match accepts any number within the same tolerance of the stored gold, keeps identifier golds and allows hedges: system 0.925; baseline 0.875; system_guard_off 0.950; system_dense 0.925.

5 10-K gold answers name an identifier (a page, a season) rather than a quantity, so they are scored as text and have no strict numeric gold. Their gold answer and the number the earlier scoring took from it:

| id | gold answer | earlier number |
|---|---|---|
| tenk-3910-b2084a81fe34 | 2033-34 season | 34 |
| tenk-6285-3128e1deb584 | On page S-1 | 1 |
| tenk-6287-dd666be3f7ca | On page S-1 | 1 |
| tenk-6279-272f29e4eb86 | On page S-1. | 1 |
| tenk-6289-206a14ceae21 | Page S-1 | 1 |

No answer was scored as hedged.

## Two-source questions

| arm | n | 10-K part right | 10-K part cited | ERP part right | ERP part cited | both right | both right and cited | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|---|
| system | 20 | 18/20 | 18/20 | 19/20 | 19/20 | 17/20 | 16/20 (95% CI 0.584 to 0.919) | 4203 | 6360 |
| baseline | 20 | 16/20 | 16/20 | 0/20 | 0/20 | 0/20 | 0/20 (95% CI 0.000 to 0.161) | 2288 | 4571 |

The dense baseline searches 10-K passages only and has no route to the ERP database: its ERP part can be right only by chance, so its two-source score is a floor for single-source retrieval, not a competitor.

The 10-K part alone against the 10-K part inside the two-source question:

- system: the 10-K part alone (core question) 19/20; the same part inside the two-source question 18/20.
- baseline: the 10-K part alone (core question) 17/20; the same part inside the two-source question 16/20.

## Database questions (system)

| kind | n | numeric n | numeric match | cite correct | list n | list precision | list recall | total correct | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|---|---|
| sql | 15 | 12 | 1.000 | 15/15 (95% CI 0.796 to 1.000) | 3 | 1.000 | 0.708 | 3/3 | 1443 | 1798 |
| anomaly | 15 | 0 | n/a | 15/15 (95% CI 0.796 to 1.000) | 0 | n/a | n/a | 0/0 | 1364 | 3344 |
| heldout_sql | 75 | 60 | 0.883 | 61/75 (95% CI 0.711 to 0.885) | 15 | 1.000 | 0.490 | 5/15 | 1477 | 2614 |
| heldout_anomaly | 15 | 0 | n/a | 15/15 (95% CI 0.796 to 1.000) | 0 | n/a | n/a | 0/0 | 1425 | 1616 |

- The 15 SQL and 15 anomaly questions of questions.csv are the questions the routing rules were written on; the anomaly routing and answer change was made after the first run missed 5 of these 15: their scores are in-sample.
- Held-out questions cover 15 companies: CAT, CB, COST, CVS, CVX, DVA, ENPH, GRMN, HSY, IRM, KO, PLTR, PTON, SBUX, SCHW. Companies left out because they are named in the answering code, its tests, the knowledge-graph evaluation, the recorded replies or the first database questions: AAPL, ABBV, ABNB, AMD, AMZN, AVGO, AZO, BAC, BRK-A, CMCSA, CMG, CRM, DAL, EA, EBAY, EFX, ETSY, F, GILD, GIS, GM, GME, GOOGL, HAS, HD, HLT, HPE, HPQ, IBM, ICE, INTU, JNJ, JPM, KR, LLY, LVS, META, MSFT, NFLX, NKE, NVDA, PG, T, TSLA, UNH, V, WMT. The held-out wordings were written without access to the routing rules or prompts.
- The answer quotes at most 5 rows of a list and the rest are in the chart, so the list recall cannot exceed the mean of min(5, total) / total over the 18 list rows: 0.926.
- Anomaly gold is every transaction tied at the company's top anomaly score; ties hold 4-20 transactions per question, and citing any one counts.

## Outcome mix

| kind | arm | n | answered | not_found | refused | clarify | error |
|---|---|---|---|---|---|---|---|
| tenk | system | 120 | 111 | 9 | 0 | 0 | 0 |
| tenk | baseline | 120 | 109 | 11 | 0 | 0 | 0 |
| tenk | system_guard_off | 120 | 114 | 6 | 0 | 0 | 0 |
| tenk | system_dense | 120 | 109 | 11 | 0 | 0 | 0 |
| sql | system | 15 | 15 | 0 | 0 | 0 | 0 |
| anomaly | system | 15 | 15 | 0 | 0 | 0 | 0 |
| two_source | system | 20 | 20 | 0 | 0 | 0 | 0 |
| two_source | baseline | 20 | 17 | 3 | 0 | 0 | 0 |
| heldout_sql | system | 75 | 75 | 0 | 0 | 0 | 0 |
| heldout_anomaly | system | 15 | 15 | 0 | 0 | 0 | 0 |

## Targets

| target | value | result |
|---|---|---|
| System strict numeric match on 10-K rows >= 0.6 | 0.920 | PASS |
| System p95 latency (s, without 429 backoff) <= 15.0 | 6.5 | PASS |

## Notes

- The answer check acted on 3 system 10-K rows (PRUNED or UNVERIFIED warning); 3/3 ended not found. On the same questions the baseline answered 3/3 and matched the gold number in 1/2 of those with a numeric gold.
- Answered wrong, system: tenk-5699-ca115ca278b2, tenk-3371-80db4918c98f, two-largest-CMG, two-spend-WMT, held-unpaid-CVS, held-unpaid-DVA, held-unpaid-HSY, held-unpaid-CVX, held-unpaid-COST, held-unpaid-KO, held-unpaid-SBUX.
- Answered wrong, baseline: tenk-3372-6ef6e2bfb12a, tenk-3719-448019358ce5, tenk-3371-80db4918c98f, two-largest-CMG.
- Answered wrong, system_guard_off: tenk-5699-ca115ca278b2, tenk-3371-80db4918c98f.
- Answered wrong, system_dense: tenk-3371-80db4918c98f.
- 17 system 10-K rows were routed through the knowledge graph; strict numeric match on those with a numeric gold: 7/7.
- p95 is numpy.percentile with linear interpolation over each group's rows; a p95 over 15 rows falls between the two slowest asks, so read it as rough.

## Images

![accuracy](accuracy.png)

![latency](latency.png)

![outcomes](outcomes.png)
