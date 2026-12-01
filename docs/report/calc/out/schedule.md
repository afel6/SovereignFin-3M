# Work breakdown, PERT and critical path

Durations are in working days. Day 0 starts at 00:00 on 2026-11-24; 2026-11-27 had no recorded work and is not a working day. The deadline is the end of 2026-12-06, working day 12. Work up to working day 6 is done; its durations are the actual git log dates, so o = m = p and the variance is 0.

## Work breakdown structure

| WBS | Element | Activity |
|---|---|---|
| 1 | SovereignFin-3M term project | - |
| 1.1 | Initiation and planning | - |
| 1.1.1 | Repository, CI gate, foundation and contracts | A |
| 1.2 | Data layer | - |
| 1.2.1 | 10-K download, cleaning and validator; synthetic ERP database | B |
| 1.3 | Engines and answering API | - |
| 1.3.1 | Retrieval engine | C |
| 1.3.2 | Anomaly engine | D |
| 1.3.3 | Orchestrator and /ask API | E |
| 1.3.4 | Knowledge graph | F |
| 1.4 | User interfaces and dashboard | - |
| 1.4.1 | Fallback UI, explorer page and core benchmark | G |
| 1.4.2 | Dashboard queries and API, app UI, answer stream | I |
| 1.5 | Evaluation and release | - |
| 1.5.1 | Evaluation re-runs, knowledge-graph and benchmark results, verify.py claims | H |
| 1.5.2 | Contributor merges, startup checks, README and slides | J |
| 1.5.3 | Milestone: system complete | M1 |
| 1.6 | Report and analysis models | - |
| 1.6.1 | Estimation and value calculations | K |
| 1.6.2 | Requirements catalogue and sections 5.2, 5.4, 5.6 | M |
| 1.6.3 | Literature review and reference check | N |
| 1.6.4 | Design diagrams (UML, DFD, fishbone) | L |
| 1.6.5 | Use-case and activity diagrams | O |
| 1.6.6 | Report sections 5.1, 5.5, 5.7 to 5.14 and slides | P |
| 1.6.7 | PDF build and slides export | R |
| 1.7 | Presentation, final check and submission | - |
| 1.7.1 | Screenshots of the live app and the video | Q |
| 1.7.2 | Final check against the brief and corrections | S |
| 1.7.3 | Names, contribution matrix approval and final PDF | T |
| 1.7.4 | Individual submission by every member | U |

## Expected time and variance

te = (o + 4m + p) / 6 and variance = ((p − o) / 6)².

| ID | te | Variance |
|---|---|---|
| A | (1 + 4 × 1 + 1) / 6 = 1.000 | ((1 − 1) / 6)² = 0.0000 |
| B | (2 + 4 × 2 + 2) / 6 = 2.000 | ((2 − 2) / 6)² = 0.0000 |
| C | (2 + 4 × 2 + 2) / 6 = 2.000 | ((2 − 2) / 6)² = 0.0000 |
| D | (2 + 4 × 2 + 2) / 6 = 2.000 | ((2 − 2) / 6)² = 0.0000 |
| E | (2 + 4 × 2 + 2) / 6 = 2.000 | ((2 − 2) / 6)² = 0.0000 |
| F | (2 + 4 × 2 + 2) / 6 = 2.000 | ((2 − 2) / 6)² = 0.0000 |
| G | (2 + 4 × 2 + 2) / 6 = 2.000 | ((2 − 2) / 6)² = 0.0000 |
| H | (3 + 4 × 3 + 3) / 6 = 3.000 | ((3 − 3) / 6)² = 0.0000 |
| I | (2 + 4 × 2 + 2) / 6 = 2.000 | ((2 − 2) / 6)² = 0.0000 |
| J | (1 + 4 × 1 + 1) / 6 = 1.000 | ((1 − 1) / 6)² = 0.0000 |
| M1 | (0 + 4 × 0 + 0) / 6 = 0.000 | ((0 − 0) / 6)² = 0.0000 |
| K | (1 + 4 × 1.5 + 2) / 6 = 1.500 | ((2 − 1) / 6)² = 0.0278 |
| L | (1 + 4 × 1.5 + 2) / 6 = 1.500 | ((2 − 1) / 6)² = 0.0278 |
| M | (0.5 + 4 × 1 + 1.5) / 6 = 1.000 | ((1.5 − 0.5) / 6)² = 0.0278 |
| N | (1 + 4 × 1.5 + 2.5) / 6 = 1.583 | ((2.5 − 1) / 6)² = 0.0625 |
| O | (0.25 + 4 × 0.5 + 1) / 6 = 0.542 | ((1 − 0.25) / 6)² = 0.0156 |
| P | (1 + 4 × 1.5 + 2) / 6 = 1.500 | ((2 − 1) / 6)² = 0.0278 |
| Q | (0.5 + 4 × 1 + 2) / 6 = 1.083 | ((2 − 0.5) / 6)² = 0.0625 |
| R | (0.25 + 4 × 0.5 + 1) / 6 = 0.542 | ((1 − 0.25) / 6)² = 0.0156 |
| S | (0.5 + 4 × 1 + 1.5) / 6 = 1.000 | ((1.5 − 0.5) / 6)² = 0.0278 |
| T | (0.25 + 4 × 0.5 + 1) / 6 = 0.542 | ((1 − 0.25) / 6)² = 0.0156 |
| U | (0.1 + 4 × 0.25 + 0.5) / 6 = 0.267 | ((0.5 − 0.1) / 6)² = 0.0044 |

## Forward and backward pass

ES = largest EF of the predecessors (0 without any); EF = ES + te; LF = smallest LS of the successors (the project end without any); LS = LF − te; slack = LS − ES.

| ID | WBS | Activity | Pred. | o | m | p | te | Var | ES | EF | LS | LF | Slack | Start | Finish | Status |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A | 1.1.1 | Repository, CI gate, foundation and contracts | - | 1 | 1 | 1 | 1.000 | 0.0000 | 0.000 | 1.000 | 0.000 | 1.000 | 0.000 | 2026-11-24 | 2026-11-24 | done |
| B | 1.2.1 | 10-K download, cleaning and validator; synthetic ERP database | - | 2 | 2 | 2 | 2.000 | 0.0000 | 0.000 | 2.000 | 1.000 | 3.000 | 1.000 | 2026-11-24 | 2026-11-25 | done |
| C | 1.3.1 | Retrieval engine | A | 2 | 2 | 2 | 2.000 | 0.0000 | 1.000 | 3.000 | 1.000 | 3.000 | 0.000 | 2026-11-25 | 2026-11-26 | done |
| D | 1.3.2 | Anomaly engine | A | 2 | 2 | 2 | 2.000 | 0.0000 | 1.000 | 3.000 | 1.000 | 3.000 | 0.000 | 2026-11-25 | 2026-11-26 | done |
| E | 1.3.3 | Orchestrator and /ask API | A | 2 | 2 | 2 | 2.000 | 0.0000 | 1.000 | 3.000 | 1.000 | 3.000 | 0.000 | 2026-11-25 | 2026-11-26 | done |
| F | 1.3.4 | Knowledge graph | A | 2 | 2 | 2 | 2.000 | 0.0000 | 1.000 | 3.000 | 1.000 | 3.000 | 0.000 | 2026-11-25 | 2026-11-26 | done |
| G | 1.4.1 | Fallback UI, explorer page and core benchmark | A | 2 | 2 | 2 | 2.000 | 0.0000 | 1.000 | 3.000 | 1.000 | 3.000 | 0.000 | 2026-11-25 | 2026-11-26 | done |
| H | 1.5.1 | Evaluation re-runs, knowledge-graph and benchmark results, verify.py claims | C, D, E, F, G | 3 | 3 | 3 | 3.000 | 0.0000 | 3.000 | 6.000 | 3.000 | 6.000 | 0.000 | 2026-11-28 | 2026-11-30 | done |
| I | 1.4.2 | Dashboard queries and API, app UI, answer stream | B, E | 2 | 2 | 2 | 2.000 | 0.0000 | 3.000 | 5.000 | 3.000 | 5.000 | 0.000 | 2026-11-28 | 2026-11-29 | done |
| J | 1.5.2 | Contributor merges, startup checks, README and slides | I | 1 | 1 | 1 | 1.000 | 0.0000 | 5.000 | 6.000 | 5.000 | 6.000 | 0.000 | 2026-11-30 | 2026-11-30 | done |
| M1 | 1.5.3 | Milestone: system complete | H, J | 0 | 0 | 0 | 0.000 | 0.0000 | 6.000 | 6.000 | 6.000 | 6.000 | 0.000 | 2026-11-30 | 2026-11-30 | done |
| K | 1.6.1 | Estimation and value calculations | M1 | 1 | 1.5 | 2 | 1.500 | 0.0278 | 6.000 | 7.500 | 6.083 | 7.583 | 0.083 | 2026-12-01 | 2026-12-02 | planned |
| L | 1.6.4 | Design diagrams (UML, DFD, fishbone) | M1 | 1 | 1.5 | 2 | 1.500 | 0.0278 | 6.000 | 7.500 | 6.083 | 7.583 | 0.083 | 2026-12-01 | 2026-12-02 | planned |
| M | 1.6.2 | Requirements catalogue and sections 5.2, 5.4, 5.6 | M1 | 0.5 | 1 | 1.5 | 1.000 | 0.0278 | 6.000 | 7.000 | 6.042 | 7.042 | 0.042 | 2026-12-01 | 2026-12-01 | planned |
| N | 1.6.3 | Literature review and reference check | M1 | 1 | 1.5 | 2.5 | 1.583 | 0.0625 | 6.000 | 7.583 | 6.000 | 7.583 | 0.000 | 2026-12-01 | 2026-12-02 | planned |
| O | 1.6.5 | Use-case and activity diagrams | M | 0.25 | 0.5 | 1 | 0.542 | 0.0156 | 7.000 | 7.542 | 7.042 | 7.583 | 0.042 | 2026-12-02 | 2026-12-02 | planned |
| P | 1.6.6 | Report sections 5.1, 5.5, 5.7 to 5.14 and slides | K, L, N, O | 1 | 1.5 | 2 | 1.500 | 0.0278 | 7.583 | 9.083 | 7.583 | 9.083 | 0.000 | 2026-12-02 | 2026-12-04 | planned |
| Q | 1.7.1 | Screenshots of the live app and the video | K, L | 0.5 | 1 | 2 | 1.083 | 0.0625 | 7.500 | 8.583 | 8.000 | 9.083 | 0.500 | 2026-12-02 | 2026-12-03 | planned |
| R | 1.6.7 | PDF build and slides export | P, Q | 0.25 | 0.5 | 1 | 0.542 | 0.0156 | 9.083 | 9.625 | 9.083 | 9.625 | 0.000 | 2026-12-04 | 2026-12-04 | planned |
| S | 1.7.2 | Final check against the brief and corrections | R | 0.5 | 1 | 1.5 | 1.000 | 0.0278 | 9.625 | 10.625 | 9.625 | 10.625 | 0.000 | 2026-12-04 | 2026-12-05 | planned |
| T | 1.7.3 | Names, contribution matrix approval and final PDF | S | 0.25 | 0.5 | 1 | 0.542 | 0.0156 | 10.625 | 11.167 | 10.625 | 11.167 | 0.000 | 2026-12-05 | 2026-12-06 | planned |
| U | 1.7.4 | Individual submission by every member | T | 0.1 | 0.25 | 0.5 | 0.267 | 0.0044 | 11.167 | 11.433 | 11.167 | 11.433 | 0.000 | 2026-12-06 | 2026-12-06 | planned |

## Critical path and probability of finishing by the deadline

Critical path: A → C → H → M1 → N → P → R → S → T → U (length 11.433 working days).

Critical paths found: 6: A → C → H → M1 → N → P → R → S → T → U; A → D → H → M1 → N → P → R → S → T → U; A → E → H → M1 → N → P → R → S → T → U; A → E → I → J → M1 → N → P → R → S → T → U; A → F → H → M1 → N → P → R → S → T → U; A → G → H → M1 → N → P → R → S → T → U. The table uses the one with the largest variance (the first on a tie).

Project variance = sum of the variances on the critical path = 0.0000 + 0.0000 + 0.0000 + 0.0000 + 0.0625 + 0.0278 + 0.0156 + 0.0278 + 0.0156 + 0.0044 = 0.1537; σ = √0.1537 = 0.3921 days.

z = (deadline − length) / σ = (12 − 11.433) / 0.3921 = 1.445

P(finish by the deadline) = Φ(z) = 0.9258 (92.6 %).

Work on K, L, M and N started on the evening of 2026-11-30, while the network starts them on 2026-12-01, so the probability is conservative.
