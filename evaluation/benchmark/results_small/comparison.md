# Benchmark: full system against plain RAG

- Target: real system
- Run date: 2026-12-02
- Strong model (SF_LLM_STRONG_MODEL): nvidia/nemotron-3.5-bolt-e4b
- Fast model (SF_LLM_FAST_MODEL): nvidia/nemotron-3.5-bolt-e4b
- LLM provider (SF_LLM_PROVIDER): nvidia
- Questions: 30 (12 numeric, 10 text, 4 sql, 4 anomaly)

## System against baseline

| Measure | System | Baseline |
|---|---|---|
| Numeric match rate (numeric rows) | 0.92 | 0.75 |
| Mean token F1 (text rows) | 0.569 | 0.845 |
| Latency p50 (ms) | 3020.9 | 1697.0 |
| Latency p95 (ms) | 4768.7 | 2600.6 |
| Errors | 0 | 0 |

## Per category

| Category | Questions | System mean token F1 | Baseline mean token F1 | System numeric match rate | Baseline numeric match rate |
|---|---|---|---|---|---|
| numeric | 12 | 0.544 | 0.583 | 0.92 | 0.75 |
| text | 10 | 0.569 | 0.845 | n/a | n/a |
| sql | 4 | 0.170 | 0.311 | n/a | n/a |
| anomaly | 4 | 0.085 | 0.000 | n/a | n/a |

## Notes

- The baseline has no database access, so it cannot answer the sql and anomaly questions; it runs on them anyway, and those rows count in its error count and latency.
- Latency covers every row, errors included: the whole POST for the system, the search plus the LLM call for the baseline.
- A row with an error has an empty answer, numeric match 0 and token F1 0.0.

Charts: [latency](latency.png), [accuracy](accuracy.png).
