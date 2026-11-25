# SovereignFin-3M

Local-first financial intelligence engine (university team project). A LangGraph supervisor routes analyst questions to:

- **Agentic RAG** over SEC 10-K question/answer snippets (Qdrant)
- **Relational Deep Learning** (PyTorch Geometric) that flags anomalous vendor transactions in a synthetic PostgreSQL database
- **Knowledge-graph retrieval**: facts from a knowledge graph added to the prompt, plus an experimental AtlasKV study

The LLM is a free hosted OpenAI-compatible API by default (NVIDIA build API); a local mode (Ollama) is planned. Embeddings, Qdrant, PostgreSQL and the graph model run locally. Data stays on the machine except the question and the retrieved snippets, which are sent to the configured LLM provider.

## Repository layout

| Folder | Contents |
|---|---|
| `data_pipeline/` | Dataset download, cleaning, synthetic data generation |
| `database/` | PostgreSQL schema (`init.sql`) and queries |
| `rag_engine/` | Retrieval and answer generation over 10-K snippets |
| `rdl_engine/` | Graph neural network for transaction anomaly detection |
| `atlas_kv/` | Knowledge-graph triples, fact retrieval and the experimental AtlasKV study |
| `orchestrator/` | LangGraph supervisor and tools |
| `frontend/` | User interface |
| `evaluation/` | Metrics and benchmark harness |
| `docs/` | Contracts, task briefs and presentation |
| `scripts/` | The local gate (`gate.py`) |

## Quick start

```bash
uv sync --group server
cp .env.example .env   # fill in passwords; NVIDIA_API_KEY only for live LLM calls
docker compose up -d   # Docker Desktop must be running
uv run uvicorn orchestrator.mock_server:app --port 8000   # mock server: canned answers matching the HTTP contract
uv run --env-file .env python -m orchestrator             # or the real server on 127.0.0.1:8000 (needs the loaded database and retrieval index)
uv run python scripts/gate.py
```

## Knowledge graph, dashboard and evaluations

These steps use more dependency groups than the quick start. `uv sync` keeps only the groups it names, so name them all:

```bash
uv sync --group server --group data --group ui --group eval
```

### Build the knowledge graph

The graph is built from the synthetic ERP tables and the committed ticker list (`data_pipeline/reference/tickers.csv`), with the embedding models of the retrieval engine. Once the models are on disk it runs offline.

```bash
uv run python -m data_pipeline.synth --out-dir data   # synthetic companies, vendors and transactions (CSV files in data/)
uv run python -m rag_engine prefetch-models           # embedding models, downloaded once into data/models/
uv run python -m atlas_kv build                       # writes the graph to data/kg/
```

Restart a running server after a rebuild. [atlas_kv/README.md](atlas_kv/README.md) has the details.

### Run the dashboard

`frontend/fallback/` holds a Streamlit dashboard. Start the mock or the real server as in the quick start, then:

```bash
uv run streamlit run frontend/fallback/app.py --server.address 127.0.0.1
```

Open http://127.0.0.1:8501. The page calls the API at http://127.0.0.1:8000; set `SF_API_BASE` to use another address. It shows every answer, citation and error as plain text.

### Run the benchmark and the knowledge-graph evaluation

Both use the real system: Docker running, the database loaded with its anomaly scores, the retrieval index and the knowledge graph built, and `NVIDIA_API_KEY` in `.env` for the calls to the real LLM.

```bash
uv run --env-file .env python -m evaluation.core run      # the system against a plain dense-retrieval baseline; resumable
uv run python -m evaluation.core report                   # rewrites the report and charts from evaluation/core/runs.csv
uv run --env-file .env python -m evaluation.kg            # answers with the knowledge-graph route on and off, LLM stubbed
uv run --env-file .env python -m evaluation.kg --live 4   # the same, plus 4 questions to the real LLM
```

`evaluation.core run` takes `--limit N`, `--ids A,B`, `--arm both|system|baseline` and `--dry-run` (a stub LLM, output in the system temp folder). When the database has changed since the questions were drawn, `run` stops and asks for `uv run --env-file .env python -m evaluation.core sample` first. The benchmark report is `evaluation/core/results.md`; the knowledge-graph evaluation writes `evaluation/kg/results.md`.

### AtlasKV study on Colab

This step is run by hand by the maintainer on Google Colab (T4 GPU); neither the gate nor CI runs it. The notebook `notebooks/atlaskv_colab.ipynb` clones the branch named by `REPO_REF` in its first code cell, which is `main`, so it runs only once `main` holds `atlas_kv/kg2kv.py`; before that it stops in section 2 with one line. The steps are in [atlas_kv/README.md](atlas_kv/README.md#running-the-atlaskv-experiment-on-colab). Its results go in `evaluation/kg/atlaskv_results.md`, a file of their own, because every `python -m evaluation.kg` run rewrites `evaluation/kg/results.md`.

## Contributing

`main` is protected: all changes arrive through pull requests and need an approving review from the code owner.

- [CONTRIBUTING.md](CONTRIBUTING.md): setup, branches, gate and pull request flow
- [AGENTS.md](AGENTS.md): repository rules for coding agents
- [docs/contracts.md](docs/contracts.md): the fixed contracts
- [docs/tasks/](docs/tasks/): task briefs
