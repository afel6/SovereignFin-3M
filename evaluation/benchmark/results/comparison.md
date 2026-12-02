# Benchmark: full system against plain RAG

- Target: mock server
- Run date: 2026-12-02
- Strong model (SF_LLM_STRONG_MODEL): default
- Fast model (SF_LLM_FAST_MODEL): default
- LLM provider (SF_LLM_PROVIDER): stub
- Questions: 30 (12 numeric, 10 text, 4 sql, 4 anomaly)

The system answers come from the mock server, which picks a canned reply by keyword, so these numbers test the benchmark itself and say nothing about answer quality.

SF_LLM_PROVIDER is stub: no baseline answer comes from a language model, so the baseline scores, errors and latency say nothing about its quality or speed.

## System against baseline

| Measure | System | Baseline |
|---|---|---|
| Numeric match rate (numeric rows) | 0.00 | 0.00 |
| Mean token F1 (text rows) | 0.012 | 0.000 |
| Latency p50 (ms) | 3.6 | 1184.5 |
| Latency p95 (ms) | 5.9 | 1475.9 |
| Errors | 0 | 30 |

## Per category

| Category | Questions | System mean token F1 | Baseline mean token F1 | System numeric match rate | Baseline numeric match rate |
|---|---|---|---|---|---|
| numeric | 12 | 0.000 | 0.000 | 0.00 | 0.00 |
| text | 10 | 0.012 | 0.000 | n/a | n/a |
| sql | 4 | 0.018 | 0.000 | n/a | n/a |
| anomaly | 4 | 0.079 | 0.000 | n/a | n/a |

## Notes

- The baseline has no database access, so it cannot answer the sql and anomaly questions; it runs on them anyway, and those rows count in its error count and latency.
- Latency covers every row, errors included: the whole POST for the system, the search plus the LLM call for the baseline.
- A row with an error has an empty answer, numeric match 0 and token F1 0.0.

Charts: [latency](latency.png), [accuracy](accuracy.png).
