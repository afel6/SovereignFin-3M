# Retrieval evaluation: test split

Models: dense BAAI/bge-small-en-v1.5 + sparse Qdrant/bm25, fused with RRF.

A retrieved passage is relevant when its context id belongs to any row of the same question group.

Recall@k is the share of the relevant passages in the first k results and MRR@10 is the mean reciprocal rank of the first relevant passage within 10.

| Setting | Queries | Recall@1 | Recall@5 | Recall@10 | MRR@10 |
|---|---|---|---|---|---|
| ticker filter on | 5564 | 0.764 | 0.934 | 0.968 | 0.842 |
| ticker filter off (mentions_company rows) | 1782 | 0.690 | 0.867 | 0.915 | 0.771 |
