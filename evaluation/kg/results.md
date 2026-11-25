# KG question set: KG on vs KG off

Questions are about held-out companies; the gold answer is any tail of the (company, relation) group. The retrieval-level run uses a stub LLM, so routes come from the keyword rules. The live run is end-to-end with the real LLM on a paced sample. KG off means the kg route is removed.

- Date: 2026-11-25
- Questions: 93
- Split: test
- Live sample size: 20
- LLM calls used: 71

## Retrieval level

| Relation | n | Evidence hit on | Evidence hit off | KG routed on |
|---|---|---|---|---|
| operates_in_sector | 24 | 75.0% | 0.0% | 100.0% |
| supplied_by | 24 | 66.7% | 0.0% | 66.7% |
| pays_late_to | 24 | 33.3% | 33.3% | 0.0% |
| shares_vendor_with | 21 | 71.4% | 4.8% | 100.0% |
| all | 93 | 61.3% | 9.7% | 65.6% |

## End to end (live LLM)

| Relation | n | Answered on | Answered off | Answer hit on | Answer hit off |
|---|---|---|---|---|---|
| operates_in_sector | 5 | 80.0% | 80.0% | 40.0% | 0.0% |
| supplied_by | 5 | 100.0% | 20.0% | 100.0% | 0.0% |
| pays_late_to | 5 | 100.0% | 100.0% | 60.0% | 60.0% |
| shares_vendor_with | 5 | 60.0% | 0.0% | 60.0% | 0.0% |
| all | 20 | 85.0% | 50.0% | 65.0% | 15.0% |

KG on beats KG off (retrieval): yes (61.3% vs 9.7%)

KG on beats KG off (end-to-end): yes (65.0% vs 15.0%)

Note: pays_late_to questions that say "pay late" go to the late_payments SQL query in both configs, so that row is confounded.

AtlasKV (optional, Colab): notebooks/atlaskv_colab.ipynb runs it on a T4 (steps in atlas_kv/README.md). Its exact match and ROUGE-L against the KG-in-context baseline are recorded in evaluation/kg/atlaskv_results.md once run, reported either way; until then it has not been run.
