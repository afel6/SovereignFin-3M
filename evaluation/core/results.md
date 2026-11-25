# Core benchmark: system vs dense baseline

## Method

- The system arm calls the answering graph in-process (`graph.answer`).
- The baseline is dense-only top-5 retrieval plus one strong-model call, with no guard.
- Question seed 20261125; questions: 150 (tenk 120, sql 15, anomaly 15).
- Models: nvidia/nemotron-3.5-bolt-e4b|nvidia/nemotron-3-ultra-550b-a55b. Code versions: bb9c20d, eb397e8, unknown.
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
| anomaly | 15 | 0 | n/a | 1.000 | 0.000 | 2004 | 2153 |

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

Observations from the answers in runs.csv (run of 2026-11-25 at eb397e8, 270 asks, 0 errors, 0 HTTP 429 replies;
the 15 anomaly questions asked again on the system arm on 2026-11-26 at bb9c20d, 15 asks, 15 model calls, 0 errors,
0 HTTP 429 replies). Every 10-K and SQL row is still the eb397e8 answer: see "Rows not asked again".

- **Scope.** The 120 10-K questions are test-split rows whose question names the company (1,782 of the 5,564 test
  rows), one per question group. 80 have a numeric gold (one non-year number in an answer of at most 20 words) and 40
  a text gold, by design: numeric match is a rate over the 80, and "F1 all" mixes both kinds in that 2:1 ratio.
- **Numeric match is the same within noise.** On the 80 numeric questions the system matches 0.900 and the baseline
  0.887 (+0.013, 95% CI -0.075 to +0.100). Both clear the 0.6 target by a wide margin.
- **Answered but wrong.** One row per arm. The system's (Hasbro production financing, gold "$0") says "no production
  financing outstanding": right in words, but the strict rule needs a 0. The baseline's (Chipotle revenue increase,
  gold $1,246,123) quotes the 2022 and 2023 revenues without the difference asked for.
- **Numbers without support.** Of the 108 answered baseline rows, one holds a number found in none of its five
  passages: a 7.5% ESPP discount (Chipotle), worked out as 100 - 92.5 although the prompt forbids computing. A match
  counts any number within 1%, so such a number does not lower numeric match. System answers pass the guard, which
  keeps a figure only when the cited evidence backs it.
- **What the guard costs and saves.** The guard acted on 6 system 10-K answers (PRUNED: a sentence whose figure the
  cited evidence does not back was removed; UNVERIFIED: what remained failed the check, so the reply is not_found).
  5 of them ended not_found. On 4 of those numeric questions the baseline answered: 3 times correctly (the guard cost
  those answers; one is the 7.5% question above) and once wrongly (the Chipotle increase, where the system declined).
  On this set the guard traded 3 correct answers for 1 wrong answer avoided.
- **The other not-found answers.** 2 more system not_found rows on numeric questions the baseline answers correctly
  carry no guard warning: the model itself answered not_found. The baseline says NOT_FOUND on 6 numeric questions the
  system answers correctly; in all 6 the gold passage is not among the dense-only top 5, which the system's company
  filter and dense + sparse search find.
- **The system cites the right passage more often**: 0.875 of the 10-K questions against 0.817 for the baseline.
- **Latency.** The system takes two model calls per 10-K question (plan, then answer): p50 6.0 s, p95 10.4 s,
  against 3.3 s and 6.2 s for the baseline's single call. Database questions take one call, because the answer is a
  template: p50 about 2.5 s on SQL questions and 2.0 s on anomaly questions. The 15 s p95 target holds.
- **Database questions.** All 15 SQL questions are answered with the gold figure present (12 of 12 numeric) and the
  gold row cited (15 of 15). Their answers quote the fetched rows verbatim, so a match there means the right row was
  fetched and quoted, not that the answer singled out the figure. Anomaly questions cite a top-scored transaction on
  15 of 15 (10 of 15 before the red-flag fix). Anomaly questions have no numeric gold: 5 to 13 transactions share
  each company's top score, and citing any of them counts as correct.
- **Red-flag answers: fixed in fba77b3/bb9c20d.** At eb397e8 all 5 misses were the phrasing "What are the 5 biggest
  red flags in the payments of ...?": the plan added the largest-invoices query to the anomaly route, the answer
  template filled its 5 quoted rows with the largest invoices, and no anomaly hit was quoted, although the first
  sentence named the anomaly scores. At bb9c20d the plan's largest-invoices query is dropped on anomaly questions,
  all 15 rows take the anomaly route alone with one model call, and each red-flag answer cites the same 5
  top-scored transactions as the other two phrasings for that company. Anomaly latency went from p50 2520 / p95
  3845 ms to 2004 / 2153 ms; the rows whose route did not change got about as much faster ("top 5 anomalies":
  median 2450 to 1958 ms; "look most suspicious": 2476 to 2075 ms), so most of that change is the model service
  and the machine, not the fix.
- **Rows not asked again.** The routing change reaches only questions the anomaly rule matches or that put an
  anomaly word after "largest/biggest/top/highest": checked over the 150 questions, that is the 15 anomaly ones and
  none of the 15 SQL or 120 10-K ones, for any plan. The template and the anomaly-hit step change nothing for a
  route without anomaly hits. 16 system 10-K rows took the knowledge-graph route, whose files were since made to
  fail closed when damaged; with the same KG files its lookups did not change: the KG retrieval level (no model
  call, evaluation/kg) gives 57/93 vs 9/93 at c85aa95 (same KG code as eb397e8) and at bb9c20d, where all 186
  asks match the a8b4644 run row for row.
- Code versions of the rows scored here: 245 "unknown" (the git lookup timed out while the machine was busy; the
  repository head was eb397e8 for that whole run), 10 eb397e8 and 15 bb9c20d (the anomaly questions). The lookup now
  waits up to 60 s.

![accuracy](accuracy.png)

![latency](latency.png)

![outcomes](outcomes.png)
