# Core benchmark: system vs dense baseline

## Method

- The system arm calls the answering graph in-process (`graph.answer`).
- The baseline is dense-only top-5 retrieval plus one strong-model call, with no guard.
- Question seed 20261125; questions: 150 (tenk 120, sql 15, anomaly 15).
- Models: nvidia/nemotron-3.5-bolt-e4b|nvidia/nemotron-3-ultra-550b-a55b. Code versions: 688a60a.
- Latency excludes the harness's own pacing waits.
- Progress: 270 of 270 planned asks have a result.
- Rows in runs.csv that ended rate_limited (asked again later): 0.

## 10-K questions

| arm | n | numeric n | numeric match | scale-blind | cite present | cite correct | not found | wrong | wrong/numeric | wrong/answered | F1 text | F1 all | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| system | 120 | 80 | 0.925 | 0.925 | 0.925 | 0.900 | 0.075 | 1 | 0.013 | 0.013 | 0.595 | 0.392 | 3586 | 6377 |
| baseline | 120 | 80 | 0.887 | 0.900 | 0.908 | 0.825 | 0.092 | 2 | 0.025 | 0.027 | 0.579 | 0.377 | 1823 | 3879 |

Paired bootstrap of numeric match, system minus baseline: +0.038 (95% CI -0.038 to +0.125, n=80).

## Outcome mix

| kind | arm | n | answered | not_found | refused | clarify | error |
|---|---|---|---|---|---|---|---|
| tenk | system | 120 | 111 | 9 | 0 | 0 | 0 |
| tenk | baseline | 120 | 109 | 11 | 0 | 0 | 0 |
| sql | system | 15 | 15 | 0 | 0 | 0 | 0 |
| anomaly | system | 15 | 15 | 0 | 0 | 0 | 0 |

## System on database questions

| kind | n | numeric n | numeric match | cite correct | not found | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|
| sql | 15 | 12 | 1.000 | 1.000 | 0.000 | 1508 | 1831 |
| anomaly | 15 | 0 | n/a | 1.000 | 0.000 | 1331 | 1555 |

## Targets

| target | value | result |
|---|---|---|
| System numeric match on 10-K numeric rows >= 0.6 | 0.925 | PASS |
| System p95 latency (s, without 429 backoff) <= 15.0 | 6.3 | PASS |

## Notes

- System numeric match is 0.038 higher than the baseline; the 95% interval includes 0.
- Answered wrong: system 1, baseline 2. Not found rate: system 0.075, baseline 0.092.
- The baseline does not run on sql and anomaly questions.

## Reading the rows

Observations from the answers in runs.csv: one run on 2026-11-26 from 01:36 to 01:57 UTC, 270 asks (150 system, 120
baseline), 390 model calls, 0 errors, 0 HTTP 429 replies, so no row had to be asked again.

- **Provenance.** Every row carries `started_at`, the UTC time its ask began (to the second), and `code_version`, the
  short git commit read just before that ask, with `-dirty` added when `git diff --name-only HEAD` or
  `git ls-files --others --exclude-standard` lists a file under orchestrator, rag_engine, atlas_kv, rdl_engine or
  evaluation/core/*.py. runs.csv, the results files and the charts are left out of that check, so writing a row never
  marks the next one dirty; a git lookup that fails records `unknown`. All 270 rows read 688a60a with no `-dirty`.
  `git status` listed three tracked files (two under rag_engine) as modified with an empty `git diff` (line endings
  only); the check reads them as clean, and the commit that records these rows changes no file the check covers. The rows of
  the earlier run (2026-11-25 at eb397e8, most of them stamped `unknown`, and 15 anomaly rows asked again at bb9c20d)
  were replaced and remain in the git history of runs.csv. Commit ids name commits of the development history,
  which are not on GitHub.
- **Scope.** The 120 10-K questions are test-split rows whose question names the company (1,782 of the 5,564 test
  rows), one per question group. 80 have a numeric gold (one non-year number in an answer of at most 20 words) and 40
  a text gold, by design: numeric match is a rate over the 80, and "F1 all" mixes both kinds in that 2:1 ratio.
- **Numeric match is the same within noise.** On the 80 numeric questions the system matches 0.925 and the baseline
  0.887 (+0.038, 95% CI -0.038 to +0.125). Both clear the 0.6 target by a wide margin.
- **Citations: higher on this sample, not significant.** The system cites the gold passage on 0.900 of the 10-K
  questions and the baseline on 0.825. The paired bootstrap of that difference (all 120 pairs, the same 10,000
  resamples and seed as numeric match) gives +0.075, 95% CI 0.000 to +0.150: the interval reaches 0, so the gain is
  not significant at the 95% level. The exact McNemar test on the 16 questions only the system cites correctly and
  the 7 only the baseline does agrees (two-sided p = 0.09).
- **Answered but wrong.** One system row: Hasbro production financing, gold "$0"; the answer says "no production
  financing outstanding", right in words, but the strict rule needs a 0. Two baseline rows, both AT&T: dividends per
  share (gold $1.11), answered with the quarterly $0.2775 only, and dividends paid (gold $8,136 million), answered as
  "$8,136" without the scale word, which the strict rule rejects and the scale-blind match accepts (baseline
  scale-blind 0.900).
- **Numbers without support.** Of the 109 answered baseline rows, one holds a number found in none of its five
  passages: Chipotle's food and beverage revenue increase, $1,246,123, worked out as the difference of the two quoted
  revenues although the prompt forbids computing. It equals the gold, so it counts as a match. System answers pass
  the guard, which keeps a figure only when the cited evidence backs it.
- **What the guard costs and saves.** The guard acted on 8 system 10-K answers (PRUNED: a sentence whose figure the
  cited evidence does not back was removed; UNVERIFIED: what remained failed the check, so the reply is not_found).
  5 of them ended not_found. On 3 of those 5, numeric questions, the baseline answered: twice correctly (one is the
  computed Chipotle increase above) and once wrongly by the strict rule (the AT&T total without its scale word). On
  this set the guard traded 2 correct answers, one of them resting on a computed number, for 1 wrong answer avoided.
- **The other not-found answers.** 2 more system not_found rows on numeric questions carry no guard warning: the
  model itself answered not_found, and the baseline answered both correctly. The baseline says NOT_FOUND on 6 numeric
  questions the system answers correctly; in 5 of them the gold passage is not among the dense-only top 5, which the
  system's company filter and dense + sparse search find; in 1 it is, and the model still declined.
- **Latency.** The system takes two model calls per 10-K question (plan, then answer): p50 3.6 s, p95 6.4 s, against
  1.8 s and 3.9 s for the baseline's single call. Database questions take one call, because the answer is a template:
  p50 1.5 s on SQL questions and 1.3 s on anomaly questions. The 15 s target holds: 6.3 s over all 150 system rows.
- **How the percentiles are taken.** p50 and p95 are numpy.percentile with linear interpolation over the rows of one
  group (n in each table); "without 429 backoff" subtracts the backoff each row recorded (0 in this run). With 15 rows,
  as in the SQL and anomaly groups, the p95 falls between the two slowest asks, so one slow ask moves it and the
  percentile rule matters: other rules give 1826 to 1844 ms (SQL) and 1528 to 1619 ms (anomaly) here, and gave 4046 to
  4741 ms for SQL on the 2026-11-25 run. Read the p95 of a 15-row group as rough.
- **Database questions.** All 15 SQL questions are answered with the gold figure present (12 of 12 numeric) and the
  gold row cited (15 of 15). Their answers quote the fetched rows verbatim, so a match there means the right row was
  fetched and quoted, not that the answer singled out the figure. All 15 anomaly questions take the anomaly route
  alone, cite 5 transactions each, and cite a top-scored one on 15 of 15. They have no numeric gold: 5 to 13
  transactions share each company's top score, and citing any of them counts as correct. The metric checks routing
  and quoting, not detection.
- **Anomaly 15 of 15 is not a held-out score.** These are the same 15 questions on which the 2026-11-25 run missed 5
  (all "What are the 5 biggest red flags in the payments of ...?": the answer quoted the largest invoices and no
  anomaly hit), and the routing and template change in fba77b3/bb9c20d was made for those misses. 15 of 15 confirms
  that change on these wordings; it is in-sample and says nothing about unseen phrasings of the same request.
- **Knowledge-graph route.** 19 system 10-K rows took the knowledge-graph route beside retrieval (16 on 2026-11-25).
- **Changes from the 2026-11-25 run.** Numeric match moved from 0.900 to 0.925 (system) and stayed 0.887 (baseline);
  citation correct moved from 0.875 to 0.900 and from 0.817 to 0.825: all inside the intervals above. 8 of the 270
  (question, arm) pairs changed their numeric or citation result, mostly between not_found and answered. Latency fell by
  about 40% in both arms (system p50 6.0 to 3.6 s, baseline 3.3 to 1.8 s, SQL 2.5 to 1.5 s). The baseline's path
  (dense search and one model call: evaluation/core/arms.py, orchestrator/llm.py, rag_engine) has no change between
  eb397e8 and 688a60a and fell as much as the system, so the speed-up comes from the model service and the machine, not
  from the code.

![accuracy](accuracy.png)

![latency](latency.png)

![outcomes](outcomes.png)
