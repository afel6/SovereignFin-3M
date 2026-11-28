# Retrieval intervals and ablation: test split

Each cell is the mean over queries with a 95% bootstrap interval: 10000 resamples of the queries with replacement, seed 20261125, 2.5th and 97.5th percentiles. Recall@k is the share of the query's relevant contexts ranked in the first k; MRR@10 is 1 / best rank within 10, else 0. Queries are resampled one by one; paired differences use the same resampled queries in both modes.

hybrid is search(): dense and BM25 fused with RRF; dense is dense_search(); BM25 is sparse_search(). All three use the same ticker filter and fallback test: when the best dense cosine inside the filter is below 0.65 (api.MIN_FILTERED_DENSE_SCORE) or the ranker's own filtered result is empty, the query runs unfiltered. BM25's filtered result is also empty when no query word occurs inside the filter, so BM25 can fall back where the other two keep the filter.

Sources: evaluation/retrieval/rows_test.csv, evaluation/retrieval/rows_test_ablation.csv

## Per mode

| Ranker | Setting | Queries | Recall@1 | Recall@5 | Recall@10 | MRR@10 |
|---|---|---|---|---|---|---|
| hybrid (RRF) | dataset ticker filter, every query (upper bound) | 5564 | 0.765 [0.753, 0.776] | 0.934 [0.928, 0.941] | 0.968 [0.963, 0.972] | 0.842 [0.834, 0.850] |
| hybrid (RRF) | ticker filter on (questions naming the company) | 1782 | 0.700 [0.678, 0.721] | 0.911 [0.897, 0.924] | 0.960 [0.951, 0.969] | 0.795 [0.780, 0.811] |
| hybrid (RRF) | ticker filter off (the same questions) | 1782 | 0.690 [0.668, 0.711] | 0.868 [0.852, 0.883] | 0.915 [0.901, 0.927] | 0.771 [0.754, 0.788] |
| dense | dataset ticker filter, every query (upper bound) | 5564 | 0.747 [0.736, 0.758] | 0.916 [0.909, 0.923] | 0.953 [0.947, 0.958] | 0.821 [0.813, 0.830] |
| dense | ticker filter on (questions naming the company) | 1782 | 0.662 [0.639, 0.684] | 0.869 [0.854, 0.885] | 0.931 [0.919, 0.942] | 0.753 [0.736, 0.770] |
| dense | ticker filter off (the same questions) | 1782 | 0.640 [0.618, 0.663] | 0.825 [0.807, 0.842] | 0.879 [0.864, 0.893] | 0.723 [0.705, 0.742] |
| BM25 | dataset ticker filter, every query (upper bound) | 5564 | 0.759 [0.748, 0.770] | 0.922 [0.915, 0.929] | 0.955 [0.949, 0.960] | 0.833 [0.825, 0.841] |
| BM25 | ticker filter on (questions naming the company) | 1782 | 0.721 [0.700, 0.741] | 0.900 [0.886, 0.913] | 0.939 [0.928, 0.949] | 0.799 [0.783, 0.815] |
| BM25 | ticker filter off (the same questions) | 1782 | 0.671 [0.649, 0.692] | 0.845 [0.828, 0.861] | 0.889 [0.874, 0.903] | 0.747 [0.730, 0.765] |

## Paired differences

| Ranker | Setting | Queries | Recall@1 | Recall@5 | Recall@10 | MRR@10 |
|---|---|---|---|---|---|---|
| hybrid (RRF) | filter on - filter off | 1782 | +0.010 [+0.001, +0.020] | +0.043 [+0.033, +0.053] | +0.045 [+0.036, +0.055] | +0.025 [+0.018, +0.032] |
| hybrid (RRF) - dense | dataset ticker filter, every query (upper bound) | 5564 | +0.018 [+0.010, +0.025] | +0.018 [+0.013, +0.024] | +0.015 [+0.011, +0.019] | +0.021 [+0.016, +0.025] |
| hybrid (RRF) - BM25 | dataset ticker filter, every query (upper bound) | 5564 | +0.006 [-0.002, +0.013] | +0.012 [+0.007, +0.017] | +0.013 [+0.009, +0.017] | +0.009 [+0.005, +0.013] |
| hybrid (RRF) - dense | ticker filter on (questions naming the company) | 1782 | +0.038 [+0.024, +0.053] | +0.042 [+0.029, +0.055] | +0.029 [+0.020, +0.039] | +0.043 [+0.033, +0.052] |
| hybrid (RRF) - BM25 | ticker filter on (questions naming the company) | 1782 | -0.021 [-0.035, -0.007] | +0.012 [+0.002, +0.022] | +0.021 [+0.012, +0.030] | -0.004 [-0.012, +0.004] |
| hybrid (RRF) - dense | ticker filter off (the same questions) | 1782 | +0.050 [+0.035, +0.065] | +0.043 [+0.031, +0.056] | +0.036 [+0.025, +0.047] | +0.048 [+0.038, +0.057] |
| hybrid (RRF) - BM25 | ticker filter off (the same questions) | 1782 | +0.019 [+0.004, +0.034] | +0.024 [+0.012, +0.035] | +0.026 [+0.016, +0.036] | +0.024 [+0.014, +0.033] |
| dense - BM25 | dataset ticker filter, every query (upper bound) | 5564 | -0.012 [-0.023, -0.002] | -0.006 [-0.013, +0.001] | -0.002 [-0.008, +0.003] | -0.011 [-0.018, -0.004] |
| dense - BM25 | ticker filter on (questions naming the company) | 1782 | -0.059 [-0.079, -0.039] | -0.030 [-0.047, -0.014] | -0.008 [-0.021, +0.005] | -0.046 [-0.061, -0.032] |
| dense - BM25 | ticker filter off (the same questions) | 1782 | -0.031 [-0.051, -0.010] | -0.020 [-0.036, -0.003] | -0.010 [-0.025, +0.004] | -0.024 [-0.039, -0.009] |
