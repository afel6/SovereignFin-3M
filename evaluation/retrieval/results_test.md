# Retrieval evaluation: test split

Models: dense BAAI/bge-small-en-v1.5 + sparse Qdrant/bm25, fused with RRF.

A retrieved passage is relevant when its context id belongs to any row of the same question group.

Recall@k is the share of the relevant passages in the first k results and MRR@10 is the mean reciprocal rank of the first relevant passage within 10.

| Setting | Queries | Recall@1 | Recall@5 | Recall@10 | MRR@10 |
|---|---|---|---|---|---|
| dataset ticker (oracle filter, upper bound) | 5564 | 0.765 | 0.934 | 0.968 | 0.842 |
| ticker filter on (mentions_company rows) | 1782 | 0.700 | 0.911 | 0.960 | 0.795 |
| ticker filter off (mentions_company rows) | 1782 | 0.690 | 0.868 | 0.915 | 0.771 |

The first row uses the dataset's ticker for every question, which the system cannot know for questions that do not name the company, so it is an upper bound. The second and third rows compare the ticker filter on and off on the same questions.

Equal fused scores are ordered by context id (the whole fused candidate list is fetched, sorted, then cut to k), so equal scores never change places between runs. No setting was chosen on the test split (settings were tuned on the dev split). Qdrant calls ran with the default 5 s limit per call and no retry.
