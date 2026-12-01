# Decision tables with rule reduction

## DT-1: Which tools answer a question when the LLM planner gives no plan (keyword routing)

Mirrors orchestrator/routing.py rule_routes (lines 132-146) and _initial_routes (lines 167-175).

| Condition | Text | Code |
|---|---|---|
| C1 | An SQL keyword rule matches (a named query fits the question) | orchestrator/routing.py:140 |
| C2 | The anomaly keyword rule matches (anomalous, suspicious, outlier, red flag) | orchestrator/routing.py:142 |
| C3 | The relation keyword rule matches (sector, competitor, supplier, shared vendor) | orchestrator/routing.py:144 |

| Action | Text |
|---|---|
| sql | Run the named SQL query |
| anomaly | Look up stored anomaly scores |
| kg | Look up knowledge-graph facts |
| rag | Search the 10-K passages |

### Full table: all 8 rules (conditions C1 C2 C3; X = action taken)

| Rule | C1 C2 C3 | sql | anomaly | kg | rag | Code |
|---|---|---|---|---|---|---|
| 1 | YYY | X | X |  |  | orchestrator/routing.py:141<br>orchestrator/routing.py:143 (the relation rule is skipped once another rule matched (line 144)) |
| 2 | YYN | X | X |  |  | orchestrator/routing.py:141<br>orchestrator/routing.py:143 |
| 3 | YNY | X |  |  |  | orchestrator/routing.py:141 (the relation rule is skipped once another rule matched (line 144)) |
| 4 | YNN | X |  |  |  | orchestrator/routing.py:141 |
| 5 | NYY |  | X |  |  | orchestrator/routing.py:143 (the relation rule is skipped once another rule matched (line 144)) |
| 6 | NYN |  | X |  |  | orchestrator/routing.py:143 |
| 7 | NNY |  |  | X | X | orchestrator/routing.py:145<br>orchestrator/routing.py:174 (a knowledge-graph question also searches the passages (line 173)) |
| 8 | NNN |  |  |  | X | orchestrator/routing.py:175 (no rule matched, so passage search is the default) |

### Rule reduction

Two rules with the same actions that differ in one condition merge into one rule with "-" (don't care) for that condition; passes repeat until no pair merges.

- Pass 1: YYY + YYN → YY-
- Pass 1: YNY + YNN → YN-
- Pass 1: NYY + NYN → NY-

### Reduced table: 5 rules

| Rule | C1 C2 C3 | sql | anomaly | kg | rag |
|---|---|---|---|---|---|
| 1 | YY- | X | X |  |  |
| 2 | YN- | X |  |  |  |
| 3 | NY- |  | X |  |  |
| 4 | NNY |  |  | X | X |
| 5 | NNN |  |  |  | X |

## DT-2: Whether a question is refused, not found, sent back for clarification or answered

Mirrors orchestrator/routing.py decide (lines 276-300).

| Condition | Text | Code |
|---|---|---|
| C1 | The planner marked the question harmful | orchestrator/routing.py:278 |
| C2 | No tool is left once tools whose data miss the asked years are dropped | orchestrator/routing.py:288 |
| C3 | An SQL query that needs a company is chosen and no company is named | orchestrator/routing.py:290 |

| Action | Text |
|---|---|
| refuse | Refuse the question |
| not_found | Reply that the data do not cover the period |
| clarify | Ask the user to name a company |
| route | Run the chosen tools and answer |

### Full table: all 8 rules (conditions C1 C2 C3; X = action taken)

| Rule | C1 C2 C3 | refuse | not_found | clarify | route | Code |
|---|---|---|---|---|---|---|
| 1 | YYY | X |  |  |  | orchestrator/routing.py:279 (the harmful check runs first) |
| 2 | YYN | X |  |  |  | orchestrator/routing.py:279 |
| 3 | YNY | X |  |  |  | orchestrator/routing.py:279 |
| 4 | YNN | X |  |  |  | orchestrator/routing.py:279 |
| 5 | NYY |  | X |  |  | orchestrator/routing.py:289 (cannot occur (C3 needs an SQL route, which C2 says is gone); the code checks C2 first) |
| 6 | NYN |  | X |  |  | orchestrator/routing.py:289 |
| 7 | NNY |  |  | X |  | orchestrator/routing.py:291 |
| 8 | NNN |  |  |  | X | orchestrator/routing.py:300 |

### Rule reduction

Two rules with the same actions that differ in one condition merge into one rule with "-" (don't care) for that condition; passes repeat until no pair merges.

- Pass 1: YYY + YYN → YY-
- Pass 1: YYY + YNY → Y-Y
- Pass 1: YYN + YNN → Y-N
- Pass 1: YNY + YNN → YN-
- Pass 1: NYY + NYN → NY-
- Pass 2: YY- + YN- → Y--
- Pass 2: Y-Y + Y-N → Y--

### Reduced table: 4 rules

| Rule | C1 C2 C3 | refuse | not_found | clarify | route |
|---|---|---|---|---|---|
| 1 | Y-- | X |  |  |  |
| 2 | NY- |  | X |  |  |
| 3 | NNY |  |  | X |  |
| 4 | NNN |  |  |  | X |
