# Retrieval tuning sweep: dev split

This repeats on the dev split the tuning that chose the shipped settings on 2026-11-25 (fallback threshold 0.65, no query instruction). The ranker comparison was added on 2026-11-26, after the test-split numbers were known, and chose nothing. Fusing dense and BM25 results with RRF was a design choice that was never swept on data, so the ranker comparisons are the only data on it. Only queries of the dev split were used.

## Rankers and query instruction

| Ranker | Setting | Queries | Recall@1 | Recall@5 | Recall@10 | MRR@10 |
|---|---|---|---|---|---|---|
| hybrid (RRF) | threshold 0.65 (shipped) | 1423 | 0.763 [0.741, 0.785] | 0.926 [0.912, 0.939] | 0.957 [0.947, 0.967] | 0.837 [0.821, 0.853] |
| dense | threshold 0.65 | 1423 | 0.729 [0.706, 0.752] | 0.897 [0.881, 0.913] | 0.943 [0.931, 0.955] | 0.805 [0.787, 0.822] |
| BM25 | threshold 0.65 | 1423 | 0.742 [0.720, 0.764] | 0.917 [0.903, 0.931] | 0.955 [0.944, 0.965] | 0.822 [0.805, 0.838] |
| hybrid (RRF) | no fallback, no instruction | 1423 | 0.764 [0.741, 0.786] | 0.928 [0.914, 0.941] | 0.960 [0.949, 0.969] | 0.838 [0.822, 0.854] |
| hybrid (RRF) | no fallback, BGE query instruction | 1423 | 0.759 [0.737, 0.781] | 0.926 [0.912, 0.939] | 0.959 [0.948, 0.969] | 0.834 [0.818, 0.850] |

## Fallback threshold

| Threshold | Right-ticker fallback | Wrong-ticker fallback | Recall@5 right ticker | Recall@5 wrong ticker |
|---|---|---|---|---|
| 0.50 | 0.000 | 0.010 | 0.928 | 0.010 |
| 0.60 | 0.000 | 0.221 | 0.928 | 0.212 |
| 0.65 (shipped) | 0.002 | 0.453 | 0.926 | 0.408 |
| 0.70 | 0.021 | 0.759 | 0.918 | 0.646 |
| 0.75 | 0.101 | 0.928 | 0.902 | 0.778 |

Dense top cosine, right ticker: p1 0.678, p5 0.729, p10 0.750, p50 0.838. wrong ticker: p50 0.656, p90 0.736, p95 0.770, p99 0.813.

The wrong ticker of a query is the next ticker in alphabetical order among the tickers of the cleaned dataset, the last wrapping to the first. At a threshold, a query keeps the filtered ranks when its best dense cosine inside the filter is at least the threshold and otherwise uses the unfiltered ranks; a query with no filtered result falls back.

Recorded by the 2026-11-25 tuning on the dev split, whose wrong-ticker rotation was not recorded: at thresholds 0.50/0.60/0.65/0.70/0.75 a right-ticker fallback of 0.000/0.000/0.002/0.021/0.101, a wrong-ticker fallback of 0.011/0.197/0.431/0.719/0.907 and Recall@5 0.929/0.929/0.927/0.919/0.902; best dense cosine p1/p5/p10/p50 0.678/0.729/0.750/0.838 (right ticker) and p50/p90/p95/p99 0.663/0.747/0.776/0.823 (wrong ticker); with no fallback, without and with the BGE query instruction, Recall@1 0.763 and 0.751, Recall@5 0.929 and 0.927, MRR@10 0.839 and 0.830.

Rows: evaluation/retrieval/rows_dev_sweep.csv; dense top cosines: evaluation/retrieval/dense_top_dev.csv.
