# Benchmark: full system against plain RAG

- Target: real system
- Run date: 2026-12-02
- Strong model (SF_LLM_STRONG_MODEL): nvidia/nemotron-3-ultra-550b-a55b
- Fast model (SF_LLM_FAST_MODEL): nvidia/nemotron-3.5-bolt-e4b
- LLM provider (SF_LLM_PROVIDER): nvidia
- Questions: 30 (12 numeric, 10 text, 4 sql, 4 anomaly)

## System against baseline

| Measure | System | Baseline |
|---|---|---|
| Numeric match rate (numeric rows) | 0.83 | 0.67 |
| Mean token F1 (text rows) | 0.734 | 0.958 |
| Latency p50 (ms) | 3951.9 | 3103.9 |
| Latency p95 (ms) | 8042.3 | 6929.1 |
| Errors | 0 | 0 |

## Per category

| Category | Questions | System mean token F1 | Baseline mean token F1 | System numeric match rate | Baseline numeric match rate |
|---|---|---|---|---|---|
| numeric | 12 | 0.586 | 0.635 | 0.83 | 0.67 |
| text | 10 | 0.734 | 0.958 | n/a | n/a |
| sql | 4 | 0.170 | 0.367 | n/a | n/a |
| anomaly | 4 | 0.085 | 0.323 | n/a | n/a |

## Notes

- The baseline has no database access, so it cannot answer the sql and anomaly questions; it runs on them anyway, and those rows count in its error count and latency.
- Latency covers every row, errors included: the whole POST for the system, the search plus the LLM call for the baseline.
- A row with an error has an empty answer, numeric match 0 and token F1 0.0.

Charts: [latency](latency.png), [accuracy](accuracy.png).
