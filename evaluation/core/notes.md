Observations from the answers in runs.csv (run of 2026-11-25, 270 asks, 0 errors, 0 HTTP 429 replies).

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
  template: p50 about 2.5 s. The 15 s p95 target holds.
- **Database questions.** All 15 SQL questions are answered with the gold figure present (12 of 12 numeric) and the
  gold row cited (15 of 15). Their answers quote the fetched rows verbatim, so a match there means the right row was
  fetched and quoted, not that the answer singled out the figure. Anomaly questions cite a top-scored transaction on
  10 of 15. All 5 misses are the phrasing "What are the 5 biggest red flags in the payments of ...?": the plan adds the
  largest-invoices query to the anomaly route, the answer template fills its 5 quoted rows with the largest invoices,
  and no anomaly hit is quoted, although the first sentence names the anomaly scores. The other two phrasings cite a
  top-scored transaction 10 times in 10. Anomaly questions have no numeric gold: 5 to 13 transactions share each
  company's top score, and citing any of them counts as correct.
- 260 rows carry code version "unknown": the git lookup timed out while the machine was busy. The repository head was
  eb397e8 for the whole run.
