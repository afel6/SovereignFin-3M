# Retrieval evaluation: test split

Models: dense BAAI/bge-small-en-v1.5 + sparse Qdrant/bm25, fused with RRF.

A retrieved passage is relevant when its context id belongs to any row of the same question group.

Recall@k is the share of the relevant passages in the first k results and MRR@10 is the mean reciprocal rank of the first relevant passage within 10.

| Setting | Queries | Recall@1 | Recall@5 | Recall@10 | MRR@10 |
|---|---|---|---|---|---|
| ticker filter on | 5564 | 0.765 | 0.934 | 0.968 | 0.842 |
| ticker filter off (mentions_company rows) | 1782 | 0.690 | 0.868 | 0.914 | 0.770 |

This table is a second run of the test split, made after search began ordering equal fused scores by
context id (the whole fused candidate list is fetched, sorted, then cut to k), so every run gives the same
ranking. That tie-break is not tuning: no setting was chosen on this split, so the rerun is allowed.
Qdrant calls ran with the default 5 s limit per call and no retry.
