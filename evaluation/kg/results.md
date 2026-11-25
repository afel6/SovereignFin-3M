# KG question set: KG on vs KG off

Questions are about held-out companies; the gold answer is any tail of the (company, relation) group. The retrieval-level run uses a stub LLM, so routes come from the keyword rules. The live run is end-to-end with the real LLM on a paced sample. KG off means the kg route is removed.

What KG off can reach: these relation facts come from the synthetic ERP data and the KG built from it. Only 14 of the 1788 vendor names appear anywhere in the 10-K corpus (common words such as Daniel, Barre or Mace; none is a supplier of a held-out company), shared-vendor pairs exist only in the ERP data, and the sector label is in the 10-K text of 2 of the 8 held-out companies (AbbVie, Intuit). So KG off can hardly reach these facts: the comparison shows that the KG route makes ERP relation facts reachable, not that retrieval got better. The questions are templates (3 rewordings per (company, relation) group), so they are not independent. Counted on 2026-11-25 over data/processed/cleaned_10k_reports.parquet and data/kg/kg_triples.parquet.

- Date: 2026-11-25
- Questions: 93 in 31 (company, relation) groups
- Split: test
- Live sample size: 4
- Live sample: operates_in_sector:ABBV:0, supplied_by:AZO:1, pays_late_to:CMG:2, shares_vendor_with:HLT:0
- LLM calls used: 14
- Asks retried after a Qdrant timeout: retrieval 0, live 0

## Retrieval level

| Relation | n | Evidence hit on | Evidence hit off | KG routed on | Errors on | Errors off |
|---|---|---|---|---|---|---|
| operates_in_sector | 24 | 18/24 (75.0%) | 0/24 (0.0%) | 24/24 (100.0%) | 0 | 0 |
| supplied_by (routing only) | 24 | 16/24 (66.7%) | 0/24 (0.0%) | 16/24 (66.7%) | 0 | 0 |
| pays_late_to | 24 | 8/24 (33.3%) | 8/24 (33.3%) | 0/24 (0.0%) | 0 | 0 |
| shares_vendor_with | 21 | 15/21 (71.4%) | 1/21 (4.8%) | 21/21 (100.0%) | 0 | 0 |
| all | 93 | 57/93 (61.3%) | 9/93 (9.7%) | 61/93 (65.6%) | 0 | 0 |
| all except pays_late_to | 69 | 49/69 (71.0%) | 1/69 (1.4%) | 61/69 (88.4%) | 0 | 0 |

### Per template (KG on)

| Relation | Template | Question | n | Routes | Gold in evidence | Ranking misses | Routing misses | Relations returned on ranking misses |
|---|---|---|---|---|---|---|---|---|
| operates_in_sector | 0 | Which sector does X operate in? | 8 | rag+kg | 8/8 | 0 | 0 | - |
| operates_in_sector | 1 | What industry is X in? | 8 | rag+kg | 3/8 | 5 | 0 | supplied_by x40 |
| operates_in_sector | 2 | In which sector is X classified? | 8 | rag+kg | 7/8 | 1 | 0 | supplied_by x8 |
| supplied_by | 0 | Who are the suppliers of X? | 8 | rag+kg | 8/8 | 0 | 0 | - |
| supplied_by | 1 | Which vendors supply X? | 8 | rag+kg | 8/8 | 0 | 0 | - |
| supplied_by | 2 | Name a vendor that X buys from. | 8 | rag | 0/8 | 0 | 8 | - |
| pays_late_to | 0 | Which vendors does X pay late? | 8 | sql | 8/8 | 0 | 0 | - |
| pays_late_to | 1 | Which suppliers does X usually pay after the due date? | 8 | rag | 0/8 | 0 | 8 | - |
| pays_late_to | 2 | To which vendors is X a late payer? | 8 | rag | 0/8 | 0 | 8 | - |
| shares_vendor_with | 0 | Which companies share vendors with X? | 7 | rag+kg | 7/7 | 0 | 0 | - |
| shares_vendor_with | 1 | Which companies have common suppliers with X? | 7 | rag+kg | 1/7 | 6 | 0 | supplied_by x48 |
| shares_vendor_with | 2 | Name a company that uses the same vendors as X. | 7 | rag+kg | 7/7 | 0 | 0 | - |

Nonsense-query control: operates_in_sector 0/8, supplied_by 8/8, pays_late_to 2/8, shares_vendor_with 0/7

supplied_by is routing only: its gold is every supplier of the company, and most of a company's facts are supplier facts, so any lookup for the company returns one (see the nonsense-query control). Its evidence hit repeats its KG-routed rate: it measures routing, not ranking.

pays_late_to is reported apart: it is never routed to the KG (template 0 matches the late_payments SQL rule in both configs; templates 1 and 2 match no rule and go to RAG only; see Routes in the per-template table), so its row says nothing about the KG. The rows "all except pays_late_to" give the totals without it.

## End to end (live LLM)

The live level runs end to end with the real LLM on a small paced sample sized to the free-tier call budget; with this few questions it illustrates, it does not measure.

| Relation | n | Answered on | Answered off | Answer hit on | Answer hit off | Errors on | Errors off |
|---|---|---|---|---|---|---|---|
| operates_in_sector | 1 | 1/1 (100.0%) | 1/1 (100.0%) | 1/1 (100.0%) | 0/1 (0.0%) | 0 | 0 |
| supplied_by (routing only) | 1 | 1/1 (100.0%) | 0/1 (0.0%) | 1/1 (100.0%) | 0/1 (0.0%) | 0 | 0 |
| pays_late_to | 1 | 1/1 (100.0%) | 1/1 (100.0%) | 0/1 (0.0%) | 0/1 (0.0%) | 0 | 0 |
| shares_vendor_with | 1 | 1/1 (100.0%) | 0/1 (0.0%) | 1/1 (100.0%) | 0/1 (0.0%) | 0 | 0 |
| all | 4 | 4/4 (100.0%) | 2/4 (50.0%) | 3/4 (75.0%) | 0/4 (0.0%) | 0 | 0 |
| all except pays_late_to | 3 | 3/3 (100.0%) | 1/3 (33.3%) | 3/3 (100.0%) | 0/3 (0.0%) | 0 | 0 |

Answered without a gold value: kg_on pays_late_to:CMG:2; kg_off operates_in_sector:ABBV:0, pays_late_to:CMG:2.
- operates_in_sector:ABBV:0 (kg_off): AbbVie Inc. operates in the biopharmaceutical sector. The company is described as a global, diversified research-based b
- pays_late_to:CMG:2 (kg_on): Results from the synthetic ERP data. vendor_payments for CMG, invoices any to any: 10 rows [1]. vendor_id=1259; vendor_n
- pays_late_to:CMG:2 (kg_off): Results from the synthetic ERP data. vendor_payments for CMG, invoices any to any: 10 rows [1]. vendor_id=1259; vendor_n

KG on beats KG off (retrieval): yes (57/93 vs 9/93)

KG on beats KG off (end-to-end): yes (3/4 vs 0/4)

"KG on beats KG off" means that more asks found a gold value with the KG route than without it; with the scope above it is a reachability result.

AtlasKV (optional, Colab): notebooks/atlaskv_colab.ipynb runs it on a T4 (steps in atlas_kv/README.md). Its exact match and ROUGE-L against the KG-in-context baseline are recorded in evaluation/kg/atlaskv_results.md once run, reported either way; until then it has not been run.
