# Retrieval evaluation: dev split

Models: dense BAAI/bge-small-en-v1.5 + sparse Qdrant/bm25, fused with RRF.

A retrieved passage is relevant when its context id belongs to any row of the same question group.

Recall@k is the share of the relevant passages in the first k results and MRR@10 is the mean reciprocal rank of the first relevant passage within 10.

| Setting | Queries | Recall@1 | Recall@5 | Recall@10 | MRR@10 |
|---|---|---|---|---|---|
| dataset ticker (oracle filter, upper bound) | 1423 | 0.763 | 0.926 | 0.957 | 0.837 |
| ticker filter on (mentions_company rows) | 425 | 0.720 | 0.922 | 0.962 | 0.809 |
| ticker filter off (mentions_company rows) | 425 | 0.689 | 0.875 | 0.922 | 0.772 |

The first row uses the dataset's ticker for every question, which the system cannot know for questions that do not name the company, so it is an upper bound. The second and third rows compare the ticker filter on and off on the same questions.
