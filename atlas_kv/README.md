# atlas_kv

Knowledge-graph facts for SovereignFin: a builder, a lookup, and a converter that turns the graph into
AtlasKV training items.

## What it holds

- `build`: reads the synthetic ERP tables and the ticker reference and writes the knowledge graph
  (triples plus one embedding per triple) under `data/kg/`.
- `lookup`: returns the facts closest to a question, optionally limited to some tickers.
- `kg2kv`: turns triples into question/key/value items in the shape AtlasKV trains on, splits them by
  entity (about 15 % of entities are held out for testing) and scores model answers.

## Commands

Build the graph (offline; needs the models used by the retrieval engine):

    uv run --no-sync python -m atlas_kv build

Look facts up from Python:

    from atlas_kv.api import lookup
    facts = lookup("Who supplies Acme?", tickers=["ACME"], k=8)

If the graph is not built, or its files do not match, `lookup` raises `KGNotBuiltError` with the
command to run; the next call tries again. A graph that loaded is kept for the life of the process (unless
its vectors turn out not to fit the embedding model), so restart the server after a rebuild.

Write the AtlasKV dataset (`sovfin_kv.json` and `sovfin_kv_split.json`):

    uv run --no-sync python -m atlas_kv kg2kv --out-dir out/kv --data-dir data

## Running the AtlasKV experiment on Colab

The notebook `notebooks/atlaskv_colab.ipynb` trains a Llama-3.2-1B AtlasKV model on the synthetic graph
and compares it with the same facts placed in the prompt. Only seeded synthetic data is used, and it is
regenerated inside Colab and checked against the hashes committed in
`data_pipeline/tests/test_synth.py`, which the laptop's data also matches.

1. Push the branch that holds `atlas_kv/kg2kv.py`, then set `REPO_REF` in the first code cell to it.
2. Open `notebooks/atlaskv_colab.ipynb` in Google Colab.
3. Choose Runtime -> Change runtime type -> T4 GPU.
4. Add a Colab secret named `HF_TOKEN` (a free Hugging Face read token) and allow the notebook to read
   it. The unsloth model is not gated; AtlasKV's training script still asks for a token.
5. Optional: set `USE_DRIVE = True` in the settings cell to keep checkpoints on Google Drive.
6. Run the cells from top to bottom. The smoke test (50 steps) prints the peak GPU memory; if it fails it
   is repeated once with batch size 4, and the full run uses that batch.
7. After a disconnect, rerun from the settings cell down to the training cell. Training resumes from the
   newest checkpoint only when `USE_DRIVE = True`, because a new Colab runtime wipes `/content`.
8. Every `python -m evaluation.kg` run rewrites `evaluation/kg/results.md`, so the AtlasKV numbers go in
   their own file. Copy the numbers from `/content/eval/summary.json` (n, exact_match, value_found,
   rouge_l for `kb` and `icl`) into `evaluation/kg/atlaskv_results.md` (a short table, with the date and
   the AtlasKV commit). Report the run either way, whichever scores higher.

Expected cost (an estimate, not run): about 9-11 GB of GPU memory and 3.5-7 hours for 3000 steps.

## Not yet run on a GPU

- The float32 patches (model load, padding constant, encoder dtype) for a T4, which has no native
  bfloat16. Each patch checks that the text it replaces is present, so another AtlasKV commit stops with
  a clear message.
- The resume file copies: resume reads `encoder.pt` and `kb_config.json` inside the step folder, while
  saving writes `<step>_encoder/encoder.pt` and `kb_config_explicit.json`.
- The evaluation flag values, the `generation` sub-command and the names of the test embedding files.
- Known risk: with `--use_kg` the resume branch may build a KBLaM configuration instead of the
  AtlasKV one. If a resumed run fails or loses its loss curve, start again from a fresh run.

## Limits

Knowledge tokens have a fixed length, so exact names and numbers can be lost. The graph holds only
categorical and relational facts; numeric facts stay with SQL and retrieval.
