# Core benchmark: system vs dense baseline

## Method

- The system arm calls the answering graph in-process (`graph.answer`).
- The baseline is dense-only top-5 retrieval plus one strong-model call, with no guard.
- Question seed 20261125; questions: 150 (tenk 120, sql 15, anomaly 15).
- Models: nvidia/nemotron-3.5-bolt-e4b|nvidia/nemotron-3-ultra-550b-a55b. Code versions: eb397e8, unknown.
- Latency excludes the harness's own pacing waits.
- Progress: 270 of 270 planned asks have a result.
- Rows in runs.csv that ended rate_limited (asked again later): 0.

## 10-K questions

| arm | n | numeric n | numeric match | scale-blind | cite present | cite correct | not found | wrong | wrong/numeric | wrong/answered | F1 text | F1 all | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| system | 120 | 80 | 0.900 | 0.900 | 0.908 | 0.875 | 0.092 | 1 | 0.013 | 0.014 | 0.577 | 0.378 | 6039 | 10361 |
| baseline | 120 | 80 | 0.887 | 0.887 | 0.900 | 0.817 | 0.100 | 1 | 0.013 | 0.014 | 0.564 | 0.371 | 3266 | 6221 |

Paired bootstrap of numeric match, system minus baseline: +0.013 (95% CI -0.075 to +0.100, n=80).

## Outcome mix

| kind | arm | n | answered | not_found | refused | clarify | error |
|---|---|---|---|---|---|---|---|
| tenk | system | 120 | 109 | 11 | 0 | 0 | 0 |
| tenk | baseline | 120 | 108 | 12 | 0 | 0 | 0 |
| sql | system | 15 | 15 | 0 | 0 | 0 | 0 |
| anomaly | system | 15 | 15 | 0 | 0 | 0 | 0 |

## System on database questions

| kind | n | numeric n | numeric match | cite correct | not found | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|
| sql | 15 | 12 | 1.000 | 1.000 | 0.000 | 2451 | 4254 |
| anomaly | 15 | 0 | n/a | 0.667 | 0.000 | 2520 | 3845 |

## Targets

| target | value | result |
|---|---|---|
| System numeric match on 10-K numeric rows >= 0.6 | 0.900 | PASS |
| System p95 latency (s, without 429 backoff) <= 15.0 | 9.9 | PASS |

## Notes

- System numeric match is 0.013 higher than the baseline; the 95% interval includes 0.
- Answered wrong: system 1, baseline 1. Not found rate: system 0.092, baseline 0.100.
- The baseline does not run on sql and anomaly questions.

## Reading the rows

Observations from the answers in runs.csv (run of 2026-11-25, 270 asks, 0 errors, 0 HTTP 429 replies).

- **Numeric match is the same within noise.** On the 80 numeric 10-K questions the system matches 0.900 and the
  baseline 0.887 (+0.013, 95% CI -0.075 to +0.100). Both clear the 0.6 target by a wide margin.
- **Neither arm invented a number.** Each arm has one answered-but-wrong row, and neither is a made-up figure. The
  system's (Hasbro production financing, gold "$0") says "no production financing outstanding": right in words, but
  the strict rule needs a 0. The baseline's (Chipotle revenue increase, gold $1,246,123) quotes the 2022 and 2023
  revenues without the difference, because the prompt forbids computing. On this set the strong model, told to copy
  numbers from the evidence, gave the guard no invented number to stop, so the data does not show the guard trading
  recall for fewer wrong numbers.
- **The not-found answers fall on different questions.** The system says not_found on 5 numeric questions that the
  baseline answers correctly; three of them carry the guard's PRUNED or UNVERIFIED warning, so the number check
  dropped the draft. The baseline says NOT_FOUND on 6 numeric questions that the system answers correctly; in all 6
  the gold passage is not among the dense-only top 5, which the system's company filter and dense + sparse search
  find.
- **The system cites the right passage more often**: 0.875 of the 10-K questions against 0.817 for the baseline.
- **Latency.** The system takes two model calls per 10-K question (plan, then answer): p50 6.0 s, p95 10.4 s,
  against 3.3 s and 6.2 s for the baseline's single call. Database questions take one call, because the answer is a
  template: p50 about 2.5 s. The 15 s p95 target holds.
- **Database questions.** All 15 SQL questions are answered with the right figure (12 of 12 numeric) and the right
  row cited (15 of 15). Anomaly questions cite a top-scored transaction on 10 of 15. All 5 misses are the phrasing
  "What are the 5 biggest red flags in the payments of ...?": the plan adds the largest-invoices query to the anomaly
  route, the answer template fills its 5 quoted rows with the largest invoices, and no anomaly hit is quoted, although
  the first sentence names the anomaly scores. The other two phrasings cite a top-scored transaction 10 times in 10.
  Anomaly questions have no numeric gold: 5 to 13 transactions share each company's top score, and citing any of them
  counts as correct.
- 260 rows carry code version "unknown": the git lookup timed out while the machine was busy. The repository head was
  eb397e8 for the whole run.

![accuracy](accuracy.png)

![latency](latency.png)

![outcomes](outcomes.png)
