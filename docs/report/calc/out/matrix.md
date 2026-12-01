# Weighted decision matrix

scores 1 (poor) to 5 (best) for each criterion; a higher score is always better, so a low cost scores high

## Criteria and weights

| ID | Criterion | Weight | Reason |
|---|---|---|---|
| coverage | Requirement coverage | 0.25 | team estimate: the system must answer free-text questions on 10-K filings and the ledger, flag anomalies and answer relation questions |
| accuracy | Answer accuracy and citations | 0.2 | team estimate: a financial answer is only useful when it is right and can be checked |
| privacy | Data privacy and KVKK | 0.2 | team estimate: supplier records hold personal data under KVKK (Law No. 6698) |
| cost | Five-year cost | 0.15 | team estimate: a small team must be able to run it |
| effort | Development effort | 0.1 | team estimate: a fixed term deadline |
| maintainability | Maintainability | 0.05 | team estimate: data and models change after delivery |
| scalability | Scalability | 0.05 | team estimate: one team, so growth matters least |

Sum of weights = 0.25 + 0.2 + 0.2 + 0.15 + 0.1 + 0.05 + 0.05 = 1.00

## Scores and weighted totals

| Option | Requirement coverage | Answer accuracy and citations | Data privacy and KVKK | Five-year cost | Development effort | Maintainability | Scalability | Weighted total |
|---|---|---|---|---|---|---|---|---|
| Local-first hybrid (chosen) | 5 | 4 | 4 | 4 | 2 | 4 | 3 | 4.00 |
| Fully hosted cloud | 5 | 4 | 2 | 2 | 4 | 3 | 5 | 3.55 |
| Rules-only BI and audit | 2 | 3 | 5 | 5 | 5 | 3 | 4 | 3.70 |
| One LLM over whole documents, no retrieval | 3 | 2 | 2 | 2 | 3 | 2 | 2 | 2.35 |

- Local-first hybrid (chosen): 0.25 × 5 + 0.2 × 4 + 0.2 × 4 + 0.15 × 4 + 0.1 × 2 + 0.05 × 4 + 0.05 × 3 = 4.00
- Fully hosted cloud: 0.25 × 5 + 0.2 × 4 + 0.2 × 2 + 0.15 × 2 + 0.1 × 4 + 0.05 × 3 + 0.05 × 5 = 3.55
- Rules-only BI and audit: 0.25 × 2 + 0.2 × 3 + 0.2 × 5 + 0.15 × 5 + 0.1 × 5 + 0.05 × 3 + 0.05 × 4 = 3.70
- One LLM over whole documents, no retrieval: 0.25 × 3 + 0.2 × 2 + 0.2 × 2 + 0.15 × 2 + 0.1 × 3 + 0.05 × 2 + 0.05 × 2 = 2.35

## Ranking

| Rank | ID | Option | Weighted total |
|---|---|---|---|
| 1 | hybrid | Local-first hybrid (chosen) | 4.00 |
| 2 | rules | Rules-only BI and audit | 3.70 |
| 3 | cloud | Fully hosted cloud | 3.55 |
| 4 | longcontext | One LLM over whole documents, no retrieval | 2.35 |

Highest weighted total: Local-first hybrid (chosen).

## Score reasons

| Option | Criterion | Score | Reason |
|---|---|---|---|
| Local-first hybrid (chosen) | Requirement coverage | 5 | retrieval, named SQL, stored anomaly scores and knowledge-graph look-ups cover every requirement |
| Local-first hybrid (chosen) | Answer accuracy and citations | 4 | answers are grounded in cited evidence and numbers are checked against it, but the hosted model can still word an answer poorly |
| Local-first hybrid (chosen) | Data privacy and KVKK | 4 | data stays local except the question and the selected evidence sent to the hosted LLM |
| Local-first hybrid (chosen) | Five-year cost | 4 | one PC and a free LLM tier; a paid tier costs a few hundred USD a year |
| Local-first hybrid (chosen) | Development effort | 2 | the most components to build, connect and test |
| Local-first hybrid (chosen) | Maintainability | 4 | each engine sits behind one api.py with written contracts and tests |
| Local-first hybrid (chosen) | Scalability | 3 | fits a team on one PC; more users need more hardware |
| Fully hosted cloud | Requirement coverage | 5 | the same design can run on managed services |
| Fully hosted cloud | Answer accuracy and citations | 4 | same grounding design with strong hosted models |
| Fully hosted cloud | Data privacy and KVKK | 2 | every record is stored and processed by third parties, possibly abroad |
| Fully hosted cloud | Five-year cost | 2 | monthly fees for three managed services plus per-token charges |
| Fully hosted cloud | Development effort | 4 | managed services remove most setup work |
| Fully hosted cloud | Maintainability | 3 | the vendors run the infrastructure, but their API and price changes must be followed |
| Fully hosted cloud | Scalability | 5 | managed services scale on demand |
| Rules-only BI and audit | Requirement coverage | 2 | only the ledger reports and rules that were written in advance |
| Rules-only BI and audit | Answer accuracy and citations | 3 | exact for the reports it has, but no answers or citations for filing questions |
| Rules-only BI and audit | Data privacy and KVKK | 5 | fully local with no outside calls |
| Rules-only BI and audit | Five-year cost | 5 | a database and a report tool only |
| Rules-only BI and audit | Development effort | 5 | SQL and rules only |
| Rules-only BI and audit | Maintainability | 3 | the rule list grows and needs manual tuning |
| Rules-only BI and audit | Scalability | 4 | SQL reports scale well |
| One LLM over whole documents, no retrieval | Requirement coverage | 3 | filing questions yes; ledger aggregates and anomaly scores are unreliable |
| One LLM over whole documents, no retrieval | Answer accuracy and citations | 2 | no grounding to rows, so numbers can be invented and are hard to check |
| One LLM over whole documents, no retrieval | Data privacy and KVKK | 2 | whole documents and ledger extracts are sent to the hosted model |
| One LLM over whole documents, no retrieval | Five-year cost | 2 | long prompts on every question, or fine-tuning compute |
| One LLM over whole documents, no retrieval | Development effort | 3 | little code, but prompt and fine-tune work |
| One LLM over whole documents, no retrieval | Maintainability | 2 | re-tuning or re-prompting whenever data change |
| One LLM over whole documents, no retrieval | Scalability | 2 | limited by the context window and per-token cost |
