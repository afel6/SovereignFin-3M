# KG question set: KG on vs KG off

Questions are about the 8 companies held out from KG2KV training. That hold-out matters only for AtlasKV training, which has not been run: the KG lookup indexes every company's triples, so for this on/off comparison the questions are not about unseen data. The gold answer is any tail of the (company, relation) group. The retrieval-level run uses a stub LLM, so routes come from the keyword rules. The live run is end-to-end with the real LLM on a paced sample. KG off means the kg route is removed.

What KG off can reach: these relation facts come from the synthetic ERP data and the KG built from it. Only 14 of the 1788 vendor names appear anywhere in the 10-K corpus (common words such as Daniel, Barre or Mace; none is a supplier of a held-out company), shared-vendor pairs exist only in the ERP data, and the sector label is in the 10-K text of 2 of the 8 held-out companies (AbbVie, Intuit). So KG off can hardly reach these facts: the comparison shows that the KG route makes ERP relation facts reachable, not that retrieval got better. The questions are templates (3 rewordings per (company, relation) group), so they are not independent. Counted on 2026-11-25 over data/processed/cleaned_10k_reports.parquet and data/kg/kg_triples.parquet.

- Date: retrieval level 2026-11-28 (19:18 to 19:18 UTC); live level 2026-11-26 (01:57 to 02:03 UTC)
- Code: retrieval level ad7cb72-dirty; live level 688a60a (commit ids name commits of the development history, which are not on GitHub)
- Questions: 93 in 31 (company, relation) groups
- Split: test (the companies held out from KG2KV training; relevant to AtlasKV only, see above)
- Live sample size: 20
- Live sample: operates_in_sector:ABBV:0, supplied_by:AZO:1, pays_late_to:CMG:2, shares_vendor_with:HLT:0, operates_in_sector:INTU:1, supplied_by:HD:2, pays_late_to:PG:0, supplied_by:ABBV:1, pays_late_to:AZO:2, shares_vendor_with:CMG:0, operates_in_sector:HLT:1, supplied_by:INTU:2, pays_late_to:HD:0, shares_vendor_with:PG:1, operates_in_sector:V:2, pays_late_to:ABBV:0, shares_vendor_with:AZO:1, operates_in_sector:CMG:2, supplied_by:HLT:0, pays_late_to:INTU:1
- LLM calls used: 68 (live level)
- Asks retried after a Qdrant timeout: retrieval 0, live 0
- Live evidence: these live lines keep every KG fact but only the cited SQL rows and 10-K passages (that run stored no other evidence).
- Latency: not recorded for 40 of 40 live asks.

Scoring: a hit counts only when the gold value comes from a record that answers the asked relation for the asked company. A KG fact answers when its text starts with "<company> <relation> " (the value is looked for after that prefix). A SQL row answers when it comes from a query listed for that relation and its ticker is the asked company's; the queries per relation are operates_in_sector: company_overview; supplied_by: vendor_payments or top_transactions; pays_late_to: late_payments; shares_vendor_with: none. A 10-K passage answers only for operates_in_sector, and only for the asked company's ticker. Evidence hit: a gold value occurs in the answering part of any record the tools returned. Answer hit: the ask was answered, a gold value occurs in the answer, and it occurs in the answering part of a record the answer cites. An errored ask is never a hit.

## Retrieval level

| Relation | n | Evidence hit on | Evidence hit off | KG routed on | Errors on | Errors off |
|---|---|---|---|---|---|---|
| operates_in_sector | 24 | 24/24 (100.0%) | 0/24 (0.0%) | 24/24 (100.0%) | 0 | 0 |
| supplied_by (routing only) | 24 | 24/24 (100.0%) | 0/24 (0.0%) | 24/24 (100.0%) | 0 | 0 |
| pays_late_to | 24 | 8/24 (33.3%) | 8/24 (33.3%) | 0/24 (0.0%) | 0 | 0 |
| shares_vendor_with | 21 | 21/21 (100.0%) | 0/21 (0.0%) | 21/21 (100.0%) | 0 | 0 |
| all | 93 | 77/93 (82.8%) | 8/93 (8.6%) | 69/93 (74.2%) | 0 | 0 |
| all except pays_late_to | 69 | 69/69 (100.0%) | 0/69 (0.0%) | 69/69 (100.0%) | 0 | 0 |

### Per template (KG on)

| Relation | Template | Question | n | Routes | Gold in evidence | Ranking misses | Routing misses | Relations returned on ranking misses |
|---|---|---|---|---|---|---|---|---|
| operates_in_sector | 0 | Which sector does X operate in? | 8 | rag+kg | 8/8 | 0 | 0 | - |
| operates_in_sector | 1 | What industry is X in? | 8 | rag+kg | 8/8 | 0 | 0 | - |
| operates_in_sector | 2 | In which sector is X classified? | 8 | rag+kg | 8/8 | 0 | 0 | - |
| supplied_by | 0 | Who are the suppliers of X? | 8 | rag+kg | 8/8 | 0 | 0 | - |
| supplied_by | 1 | Which vendors supply X? | 8 | rag+kg | 8/8 | 0 | 0 | - |
| supplied_by | 2 | Name a vendor that X buys from. | 8 | rag+kg | 8/8 | 0 | 0 | - |
| pays_late_to | 0 | Which vendors does X pay late? | 8 | sql | 8/8 | 0 | 0 | - |
| pays_late_to | 1 | Which suppliers does X usually pay after the due date? | 8 | rag | 0/8 | 0 | 8 | - |
| pays_late_to | 2 | To which vendors is X a late payer? | 8 | rag | 0/8 | 0 | 8 | - |
| shares_vendor_with | 0 | Which companies share vendors with X? | 7 | rag+kg | 7/7 | 0 | 0 | - |
| shares_vendor_with | 1 | Which companies have common suppliers with X? | 7 | rag+kg | 7/7 | 0 | 0 | - |
| shares_vendor_with | 2 | Name a company that uses the same vendors as X. | 7 | rag+kg | 7/7 | 0 | 0 | - |

Nonsense-query control: operates_in_sector 0/8, supplied_by 8/8, pays_late_to 2/8, shares_vendor_with 0/7

Of the 69 kg_on asks routed to the KG, 69 found a gold value. The lookup ranks only facts of the relation the question asks about, so a routed ask finds one whenever the company has a fact of that relation: evidence hit on measures reach through the KG route, not ranking.

supplied_by is routing only: its gold is every supplier of the company, and most of a company's facts are supplier facts, so any lookup for the company returns one (see the nonsense-query control). Its evidence hit repeats its KG-routed rate: it measures routing, not ranking.

pays_late_to is reported apart: it is never routed to the KG (template 0 matches the late_payments SQL rule in both configs; templates 1 and 2 match no rule and go to RAG only; see Routes in the per-template table), so its row says nothing about the KG. The rows "all except pays_late_to" give the totals without it.

## End to end (live LLM)

The live level runs end to end with the real LLM on a small paced sample sized to the free-tier call budget; with this few questions it illustrates, it does not measure.

| Relation | n | Answered on | Answered off | Answer hit on | Answer hit off | Errors on | Errors off |
|---|---|---|---|---|---|---|---|
| operates_in_sector | 5 | 5/5 (100.0%) | 3/5 (60.0%) | 4/5 (80.0%) | 0/5 (0.0%) | 0 | 0 |
| supplied_by (routing only) | 5 | 5/5 (100.0%) | 1/5 (20.0%) | 4/5 (80.0%) | 0/5 (0.0%) | 0 | 0 |
| pays_late_to | 6 | 6/6 (100.0%) | 6/6 (100.0%) | 3/6 (50.0%) | 3/6 (50.0%) | 0 | 0 |
| shares_vendor_with | 4 | 3/4 (75.0%) | 0/4 (0.0%) | 3/4 (75.0%) | 0/4 (0.0%) | 0 | 0 |
| all | 20 | 19/20 (95.0%) | 10/20 (50.0%) | 14/20 (70.0%) | 3/20 (15.0%) | 0 | 0 |
| all except pays_late_to | 14 | 13/14 (92.9%) | 4/14 (28.6%) | 11/14 (78.6%) | 0/14 (0.0%) | 0 | 0 |

### Sector answers: strict GICS label and lenient sector match

| Row | n | Strict on | Lenient on | Strict off | Lenient off |
|---|---|---|---|---|---|
| retrieval: operates_in_sector | 24 | 24/24 (100.0%) | 24/24 (100.0%) | 0/24 (0.0%) | 17/24 (70.8%) |
| live: operates_in_sector | 5 | 4/5 (80.0%) | 5/5 (100.0%) | 0/5 (0.0%) | 3/5 (60.0%) |
| live: all | 20 | 14/20 (70.0%) | 15/20 (75.0%) | 3/20 (15.0%) | 6/20 (30.0%) |
| live: all except pays_late_to | 14 | 11/14 (78.6%) | 12/14 (85.7%) | 0/14 (0.0%) | 3/14 (21.4%) |

Strict is the GICS label and is the headline. Lenient also accepts an industry word of that sector when the same word occurs in the answer and in a cited answering record (at the evidence level: in an answering record). The word map is SECTOR_WORDS in evaluation/kg/scoring.py, written after reading the answers. The two columns are never merged.

Answered without a gold value from a cited answering record: kg_on pays_late_to:CMG:2, pays_late_to:AZO:2, operates_in_sector:HLT:1, supplied_by:INTU:2, pays_late_to:INTU:1; kg_off operates_in_sector:ABBV:0, pays_late_to:CMG:2, supplied_by:ABBV:1, pays_late_to:AZO:2, operates_in_sector:HLT:1, operates_in_sector:V:2, pays_late_to:INTU:1.
- operates_in_sector:ABBV:0 (kg_off): AbbVie Inc. operates in the biopharmaceutical sector. It is described as a global, diversified research-based biopharmac
- pays_late_to:CMG:2 (kg_on): Results from the synthetic ERP data. vendor_payments for CMG, invoices any to any: 10 rows [1]. vendor_id=1259; vendor_n
- pays_late_to:CMG:2 (kg_off): Results from the synthetic ERP data. vendor_payments for CMG, invoices any to any: 10 rows [1]. vendor_id=1259; vendor_n
- supplied_by:ABBV:1 (kg_off): According to the evidence, in 2021 three wholesale distributors — McKesson Corporation, Cardinal Health, Inc. and Ameris
- pays_late_to:AZO:2 (kg_on): Results from the synthetic ERP data. vendor_payments for AZO, invoices any to any: 10 rows [1]. vendor_id=297; vendor_na
- pays_late_to:AZO:2 (kg_off): Results from the synthetic ERP data. vendor_payments for AZO, invoices any to any: 10 rows [1]. vendor_id=297; vendor_na
- operates_in_sector:HLT:1 (kg_on): Hilton Worldwide Holdings Inc. is in the hospitality industry, described as one of the largest hospitality companies in 
- operates_in_sector:HLT:1 (kg_off): Hilton Worldwide Holdings Inc. is in the hospitality industry, described as one of the largest hospitality companies in 
- supplied_by:INTU:2 (kg_on): Intuit Inc. shares vendors with several companies, including eBay Inc., Amazon.com, Inc., Johnson & Johnson, HP Inc., Eq
- operates_in_sector:V:2 (kg_off): Visa Inc. is classified as a global payments technology company that facilitates global commerce and money movement acro
- pays_late_to:INTU:1 (kg_on): Results from the synthetic ERP data. vendor_payments for INTU, invoices any to any: 10 rows [1]. vendor_id=1202; vendor_
- pays_late_to:INTU:1 (kg_off): Results from the synthetic ERP data. vendor_payments for INTU, invoices any to any: 10 rows [1]. vendor_id=1202; vendor_

KG on beats KG off (retrieval): yes (77/93 vs 8/93)

KG on beats KG off (end-to-end): yes (14/20 vs 3/20)

"KG on beats KG off" means that more asks found a gold value with the KG route than without it; with the scope above it is a reachability result.

## Changes since the previous run

23 asks changed: 8 by route, 12 by asked-relation filter, 0 by KG facts, 0 by outcome, 3 by source rule, 0 unexplained.

- retrieval kg_on: 57/93 before, 77/93 now (+8 route, +12 asked-relation filter)
- retrieval kg_off: 9/93 before, 8/93 now (-1 source rule)
- live kg_on: 15/20 before, 14/20 now (-1 source rule)
- live kg_off: 4/20 before, 3/20 now (-1 source rule)

Asks with the same hit whose route, KG facts or outcome changed: 29 (29 asked-relation filter)

| Level | Question | Arm | Hit before | Hit now | Cause |
|---|---|---|---|---|---|
| retrieval | operates_in_sector:ABBV:1 | kg_on | no | yes | asked-relation filter: KG facts supplied_by x8 -> operates_in_sector x1 |
| retrieval | operates_in_sector:AZO:1 | kg_on | no | yes | asked-relation filter: KG facts supplied_by x8 -> operates_in_sector x1 |
| retrieval | operates_in_sector:CMG:1 | kg_on | no | yes | asked-relation filter: KG facts supplied_by x8 -> operates_in_sector x1 |
| retrieval | operates_in_sector:HD:1 | kg_on | no | yes | asked-relation filter: KG facts supplied_by x8 -> operates_in_sector x1 |
| retrieval | operates_in_sector:HLT:1 | kg_on | no | yes | asked-relation filter: KG facts supplied_by x8 -> operates_in_sector x1 |
| retrieval | operates_in_sector:HLT:2 | kg_on | no | yes | asked-relation filter: KG facts supplied_by x8 -> operates_in_sector x1 |
| retrieval | shares_vendor_with:ABBV:1 | kg_on | no | yes | asked-relation filter: KG facts supplied_by x8 -> shares_vendor_with x8 |
| retrieval | shares_vendor_with:AZO:1 | kg_on | no | yes | asked-relation filter: KG facts supplied_by x8 -> shares_vendor_with x5 |
| retrieval | shares_vendor_with:CMG:1 | kg_on | no | yes | asked-relation filter: KG facts supplied_by x8 -> shares_vendor_with x8 |
| retrieval | shares_vendor_with:HD:1 | kg_on | no | yes | asked-relation filter: KG facts supplied_by x8 -> shares_vendor_with x8 |
| retrieval | shares_vendor_with:HLT:1 | kg_on | no | yes | asked-relation filter: KG facts supplied_by x8 -> shares_vendor_with x8 |
| retrieval | shares_vendor_with:INTU:1 | kg_on | no | yes | asked-relation filter: KG facts supplied_by x8 -> shares_vendor_with x8 |
| retrieval | shares_vendor_with:PG:1 | kg_off | yes | no | source rule |
| retrieval | supplied_by:ABBV:2 | kg_on | no | yes | route rag -> rag+kg |
| retrieval | supplied_by:AZO:2 | kg_on | no | yes | route rag -> rag+kg |
| retrieval | supplied_by:CMG:2 | kg_on | no | yes | route rag -> rag+kg |
| retrieval | supplied_by:HD:2 | kg_on | no | yes | route rag -> rag+kg |
| retrieval | supplied_by:HLT:2 | kg_on | no | yes | route rag -> rag+kg |
| retrieval | supplied_by:INTU:2 | kg_on | no | yes | route rag -> rag+kg |
| retrieval | supplied_by:PG:2 | kg_on | no | yes | route rag -> rag+kg |
| retrieval | supplied_by:V:2 | kg_on | no | yes | route rag -> rag+kg |
| live | pays_late_to:AZO:2 | kg_on | yes | no | source rule |
| live | pays_late_to:AZO:2 | kg_off | yes | no | source rule |

Route: the sources the router chose differ from the earlier run. Asked-relation filter: the facts the lookup returned are now all of the relation the question asks about, where the earlier run also returned facts of other relations; the lookup ranks only facts of the relation it reads from the wording (atlas_kv.api.asked_relations), so another relation's facts no longer take the places of the asked one. KG facts: the relations of the facts the lookup returned differ in another way. Outcome: the outcome differs. Source rule: the earlier run counted a gold value found anywhere in the evidence (retrieval) or in the answer (live); the current rule needs it in a record that answers the asked relation. Unexplained: none of these applies.

AtlasKV (optional, Colab): notebooks/atlaskv_colab.ipynb runs it on a T4 (steps in atlas_kv/README.md). Its exact match and ROUGE-L against the KG-in-context baseline are recorded in evaluation/kg/atlaskv_results.md once run, reported either way; until then it has not been run.
