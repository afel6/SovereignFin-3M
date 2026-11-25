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
