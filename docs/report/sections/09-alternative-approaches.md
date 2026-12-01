# 5.9 Alternative Approaches

Four architectures were compared against the same requirements (the functional and non-functional requirements
in 5.4): the chosen local-first hybrid and three alternatives. The weights, scores and totals are copied by script
from `docs/report/calc/out/matrix.md`, and the advantages and disadvantages from its input file,
`docs/report/calc/inputs/matrix.json`. One command writes the matrix: `uv run --no-sync python -m
docs.report.calc.build`.

## At least three alternative solutions or architectures

### Chosen architecture: local-first hybrid

PostgreSQL with the synthetic ERP data, Qdrant with the 10-K passage index, the embedding models, the stored
anomaly scores of the gradient-boosted tree model and the knowledge-graph files all run on one PC, and every
service listens on 127.0.0.1 only. A hosted, OpenAI-compatible LLM (the NVIDIA build API by default) receives only
the question and the evidence chosen for it; it plans the route and writes the draft answer. The database is read
only through five named, parameterised queries under a read-only role (FR-11), and the answer check keeps only
the sentences that the cited evidence supports (FR-14). A fully local LLM mode (an Ollama model on the same
machine) is defined in the API contract but not configured in the delivered setup, so a local-mode request gets
a 503 reply (`docs/contracts.md`). The layers and the deployment are drawn in 5.7 and 5.8.

### Alternative 1: fully hosted cloud

The same functions on managed services: a commercial LLM API, a managed vector database for the 10-K passages and
a managed cloud SQL database for the ledger. The application code would change little, but the filings, the
ledger and the anomaly scores would all be stored and processed by the service providers.

### Alternative 2: rules-only BI and audit

No LLM and no text retrieval. Fixed SQL reports over the ledger are shown in a report tool, and hand-written fraud
rules (for example duplicate invoices, amount spikes and payments split under an approval limit) flag invoices.
Users pick from the reports that exist; questions about the 10-K filings are out of reach.

### Alternative 3: one LLM over whole documents, no retrieval

A long-context or fine-tuned LLM receives whole filings and ledger extracts in its prompt and answers directly.
There is no passage index, no named query and no anomaly model; the model reads, counts and sums by itself.

## Advantages and disadvantages of each

The lists below are the team's assessment of each design, reasoned from how it works; the scores in the matrix
follow from them.

### Local-first hybrid (chosen)

Advantages:

<!-- copied from ../calc/inputs/matrix.json, option hybrid, advantages; copy again after a calc rebuild -->

- Covers every question type: filings, ledger, anomalies and relations
- Answers cite the passages, rows and scores they use
- Company data stays local; only the question and selected evidence reach the hosted LLM
- Runs on one PC with a free LLM tier

<!-- end of copied block -->

Disadvantages:

<!-- copied from ../calc/inputs/matrix.json, option hybrid, disadvantages; copy again after a calc rebuild -->

- Four engines and an orchestrator are the most work to build and test
- One PC limits the number of users
- Depends on a hosted LLM unless local mode is set up

<!-- end of copied block -->

### Fully hosted cloud

Advantages:

<!-- copied from ../calc/inputs/matrix.json, option cloud, advantages; copy again after a calc rebuild -->

- Least infrastructure to run
- Scales with demand
- Strongest hosted models available

<!-- end of copied block -->

Disadvantages:

<!-- copied from ../calc/inputs/matrix.json, option cloud, disadvantages; copy again after a calc rebuild -->

- All ledgers and filings leave the organisation, which needs KVKK transfer safeguards
- Pay-per-use fees for the LLM, the vector database and the SQL database
- Vendor lock-in and API changes

<!-- end of copied block -->

### Rules-only BI and audit

Advantages:

<!-- copied from ../calc/inputs/matrix.json, option rules, advantages; copy again after a calc rebuild -->

- Cheapest and simplest to build
- Exact, repeatable numbers
- Nothing leaves the organisation

<!-- end of copied block -->

Disadvantages:

<!-- copied from ../calc/inputs/matrix.json, option rules, disadvantages; copy again after a calc rebuild -->

- Cannot answer free-text questions or search the 10-K filings
- Fixed rules miss new fraud patterns that a learned model scores
- Every new question needs a new report

<!-- end of copied block -->

### One LLM over whole documents, no retrieval

Advantages:

<!-- copied from ../calc/inputs/matrix.json, option longcontext, advantages; copy again after a calc rebuild -->

- Simple pipeline: one model call per question
- Handles free-text questions on filings

<!-- end of copied block -->

Disadvantages:

<!-- copied from ../calc/inputs/matrix.json, option longcontext, disadvantages; copy again after a calc rebuild -->

- Ledger totals and counts are not computed but guessed by the model
- Weak or no citations, so answers cannot be checked
- Long prompts or fine-tuning are expensive and must be redone when data changes
- Whole documents go to the hosted model

<!-- end of copied block -->

## A weighted decision matrix comparing them, with the reason for the final choice

### Criteria and weights

Each option is scored from 1 to 5 on seven criteria, and each score is multiplied by the criterion's weight. The
weights are team estimates, each with its reason; requirement coverage weighs most because an option that cannot
answer the questions of 5.2 fails the project whatever else it does well.

<!-- copied from ../calc/out/matrix.md, block introduction; copy again after a calc rebuild -->

scores 1 (poor) to 5 (best) for each criterion; a higher score is always better, so a low cost scores high

<!-- end of copied block -->

<!-- copied from ../calc/out/matrix.md, block "Criteria and weights"; copy again after a calc rebuild -->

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

<!-- end of copied block -->

### Scores and weighted totals

<!-- copied from ../calc/out/matrix.md, block "Scores and weighted totals"; copy again after a calc rebuild -->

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

<!-- end of copied block -->

### Ranking

<!-- copied from ../calc/out/matrix.md, block "Ranking"; copy again after a calc rebuild -->

| Rank | ID | Option | Weighted total |
|---|---|---|---|
| 1 | hybrid | Local-first hybrid (chosen) | 4.00 |
| 2 | rules | Rules-only BI and audit | 3.70 |
| 3 | cloud | Fully hosted cloud | 3.55 |
| 4 | longcontext | One LLM over whole documents, no retrieval | 2.35 |

Highest weighted total: Local-first hybrid (chosen).

<!-- end of copied block -->

### Reason for each score

<!-- copied from ../calc/out/matrix.md, block "Score reasons"; copy again after a calc rebuild -->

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

<!-- end of copied block -->

### Reason for the final choice

The local-first hybrid has the highest weighted total, 4.00, ahead of rules-only BI and audit
(3.70), the fully hosted cloud (3.55) and one LLM over whole documents (2.35). It was
chosen for these reasons:

1. **It covers the requirements without giving up privacy.** It shares the top score for requirement coverage
   (5, weight 0.25) with the cloud option, but scores 4 against
   2 on data privacy and 4 against 2 on five-year cost. In the
   cloud option every ledger record would be stored and processed by third parties, possibly abroad, and a
   transfer abroad needs a basis under KVKK Article 9 (5.10, legal feasibility).
2. **The runner-up cannot answer the core questions.** Rules-only BI is the most private, the cheapest and the
   easiest to build (5, 5 and 5), but scores
   2 on requirement coverage: it cannot answer free-text questions or search the 10-K filings,
   which is the first problem in 5.2 and the purpose of FR-08 and FR-10.
3. **Answers must be checkable.** One LLM over whole documents scores 2 on answer
   accuracy and citations, because its totals and counts are not computed from rows and cannot be traced to them,
   while the hybrid (4) cites the passages, rows and scores it used (FR-03) and drops sentences
   whose numbers the evidence does not support (FR-14).

The choice accepts two weaknesses. The hybrid scores 2 on development effort, the lowest of all
options, because four engines and an orchestrator had to be built and tested; the fixed contracts and parallel
increments of 5.5 made that effort fit the schedule, and the system was complete at milestone M1. It scores
3 on scalability, because one PC serves one team; a larger organisation would move the same
services to bigger hardware. Its remaining dependence on a hosted LLM is limited to the question and the selected
evidence, and the local LLM mode in the contract is the path to remove it.
