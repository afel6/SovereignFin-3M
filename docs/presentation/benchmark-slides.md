---
marp: true
title: "SovereignFin-3M: benchmark against plain RAG"
paginate: true
style: |
  section { font-size: 25px; }
  pre { font-size: 18px; }
  table { font-size: 21px; }
---

# Benchmark against plain RAG: the problem

SovereignFin-3M answers financial questions from text in 10-K filings and from a company database (vendors, invoices, payments, anomaly scores).

**Plain RAG** (retrieval-augmented generation) is the simple alternative: search the filings, put the found passages into a prompt, and ask a language model.

The benchmark asks:

- Does the full system give more accurate answers than plain RAG with the same strong model?
- How long does each one take?

It uses 30 questions with known answers. Target: **real system**. Run date: 2026-12-02.

<!-- source: evaluation/benchmark/results/comparison.md (Target, Run date, Questions) -->

---

# System overview

```text
question -> POST /ask
         -> plan (fast model)
         -> tools: 10-K passage search ....... Qdrant
                   named read-only SQL ....... PostgreSQL (synthetic data)
                   stored anomaly scores ..... PostgreSQL (synthetic data)
                   knowledge graph facts ..... local files
         -> write the answer (strong model) -> check it against the evidence
         -> cited answer + optional chart
```

- Strong model: `nvidia/nemotron-3-ultra-550b-a55b`
- Fast model: `nvidia/nemotron-3.5-bolt-e4b`
- LLM provider: `nvidia`, a hosted API. The search, the databases and the other tools run locally.
- An answer that comes only from the database is a template filled with the query's rows. The strong model does not write it.

<!-- source: evaluation/benchmark/results/comparison.md (Strong model, Fast model, LLM provider); orchestrator/graph.py and orchestrator/nodes.py (steps) -->

---

# Method: the questions and the baseline

- **Questions**: 30 (12 numeric, 10 text, 4 sql, 4 anomaly)
  - numeric and text: the known answers come from the cleaned 10-K data
  - sql and anomaly: the known answers come from read-only queries on the synthetic database
- **System**: `POST /ask` in cloud mode
- **Baseline**: a search over the 10-K passages, then one call to the same strong model with the top passages in the prompt. It may answer only from those passages.
- Both get every question once, in file order, with a pause between calls.

**The baseline has no database access, so it cannot answer the sql and anomaly questions.** It runs on them anyway.

<!-- source: evaluation/benchmark/results/comparison.md (Questions, Notes); evaluation/benchmark/run_benchmark.py (both systems); evaluation/benchmark/questions.csv -->

---

# Method: the measures

- **Numeric match rate** (numeric rows): the share of answers with at least one number close to the known number. The other numbers in the answer are not checked.
- **Mean token F1**: how many words the answer shares with the known answer, a short sentence. Extra words lower it, and the source markers in the system's answers count as words.
- **Latency p50 and p95** in ms, over every row: the whole POST for the system, the search plus the LLM call for the baseline. The pause between calls is not counted.
- **Errors**: rows that end in a timeout, a failed connection or request, an HTTP error, an unreadable reply, a failed search or an LLM error. Such a row has an empty answer, token F1 0.0 and, on a numeric row, numeric match 0.

<!-- source: evaluation/benchmark/results/comparison.md (Notes: latency and error rows); evaluation/benchmark/metrics.py and evaluation/benchmark/run_benchmark.py (definitions) -->

---

# Results: accuracy

![bg right:52% fit Accuracy chart: numeric match rate and mean token F1 on text questions, system and baseline](../../evaluation/benchmark/results/accuracy.png)

| Measure | System | Baseline |
|---|---|---|
| Numeric match rate (numeric rows) | 0.83 | 0.67 |
| Mean token F1 (text rows) | 0.734 | 0.958 |

Target: real system. In this run:

- **The baseline beats the system on text token F1.**
- The system is higher on the numeric match rate.

The chart rounds the token F1 values.

<!-- source: evaluation/benchmark/results/comparison.md (System against baseline); evaluation/benchmark/results/accuracy.png -->

---

# Results: latency and errors

![bg right:52% fit Latency chart: p50 and p95 in milliseconds, system and baseline](../../evaluation/benchmark/results/latency.png)

| Measure | System | Baseline |
|---|---|---|
| Latency p50 (ms) | 3951.9 | 3103.9 |
| Latency p95 (ms) | 8042.3 | 6929.1 |
| Errors | 0 | 0 |

Target: real system. In this run:

- **The baseline beats the system on p50 and on p95.**
- The sql and anomaly rows count too, for both.
- Neither had an error.

<!-- source: evaluation/benchmark/results/comparison.md (System against baseline, Notes); evaluation/benchmark/results/latency.png -->

---

# Results by category

<style scoped>section { font-size: 22px; } table { font-size: 18px; }</style>

| Category | Questions | System mean token F1 | Baseline mean token F1 | System numeric match rate | Baseline numeric match rate |
|---|---|---|---|---|---|
| numeric | 12 | 0.586 | 0.635 | 0.83 | 0.67 |
| text | 10 | 0.734 | 0.958 | n/a | n/a |
| sql | 4 | 0.170 | 0.367 | n/a | n/a |
| anomaly | 4 | 0.085 | 0.323 | n/a | n/a |

- **The baseline has the higher mean token F1 in every category**, also on sql and anomaly.
- The baseline scores lower on sql and anomaly than on text because it has no database access: its replies say that the passages do not contain the answer. Token F1 still counts the words such a reply shares with the known answer.
- The system's sql and anomaly replies list database fields and rows, so few of their words are in the one-sentence known answer.
- Token F1 does not show whether a database answer is correct, and no other measure here does. In the late-payments answer, the system states another day threshold than the question.

<!-- source: evaluation/benchmark/results/comparison.md (Per category, Notes); evaluation/benchmark/results/results.csv (the sql and anomaly answers) -->

---

# Limits

<style scoped>section { font-size: 23px; }</style>

- **Filings**: one filing year per company, as short snippets, and no page numbers. A citation points to a passage, not to a page.
- **Database**: synthetic. The sql and anomaly rows say nothing about real company records.
- **LLM**: a free-tier hosted API. The results depend on the models named in this deck; other models can give other results.
- **Size**: 30 questions, one run. There is no repeat and no confidence interval, so a small difference may be chance.
- **Rate limit**: no published free-tier limit was found. The pause between calls is based on a community-reported, unofficial figure.
- **Measures**: no measure checks that a database answer is correct. Token F1 measures wording. Numeric match accepts any close number in the answer. Citations are not scored.
- **Known answers**: the 10-K ones come from the dataset; some restate its figure in a short sentence. For the Dollar Tree store count and the Eli Lilly financing cash flow, the source passage alone does not clearly give the known answer. Neither system matched them.

<!-- source: evaluation/benchmark/results/comparison.md (Questions); evaluation/benchmark/questions.csv; evaluation/benchmark/results/results.csv; evaluation/benchmark/run_benchmark.py (rate limit comment); evaluation/benchmark/metrics.py; README.md (Known limitations); docs/tasks/M8-benchmark-and-presentation.md (Questions: dataset) -->

---

# Next steps

- Score the sql and anomaly answers against the known database value.
- Score text answers for correctness as well as for wording, and report token F1 without the source markers too.
- Check the day threshold of the late-payments answer.
- Score citations.
- Use more questions and repeat the run, to show how much the results vary.

<!-- No numbers on this slide. -->
