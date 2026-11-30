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
`data_pipeline/tests/test_synth.py` and against the run's `data/manifest.json`.

1. Make sure the branch the notebook clones holds `atlas_kv/kg2kv.py`. `REPO_REF` in the first code
   cell is `main`; until `main` holds this code, set `REPO_REF` to a branch that does. Section 2 stops
   with one line when the branch has no `atlas_kv/kg2kv.py`, and prints the commit it cloned.
2. Open `notebooks/atlaskv_colab.ipynb` in Google Colab.
3. Choose Runtime -> Change runtime type -> T4 GPU.
4. Add a Colab secret named `HF_TOKEN` (a free Hugging Face read token) and allow the notebook to read
   it. The unsloth model is not gated; AtlasKV's training script still asks for a token. The token
   reaches that script only through the `HF_TOKEN` environment variable, never on a command line, and
   its printed arguments show `***`.
5. Optional: set `USE_DRIVE = True` in the settings cell to keep checkpoints on Google Drive. Each
   checkpoint is about 5 GB and the older one is deleted after each save, but files deleted on a
   mounted Drive go to the Drive bin and still count against the quota until it is emptied (not
   checked on a real Drive). On a free 15 GB Drive, empty the bin after each save (every 500 steps).
6. Run the cells from top to bottom. The AtlasKV environment installs `torch==2.5.1` (a CUDA 12.4
   build) and stops with one line if its torch cannot see the GPU. The smoke test (50 steps) prints the
   model's weight dtypes and the peak GPU memory, and stops unless the model loaded in float32. Only
   an out-of-memory failure (`CUDA out of memory` in its output) is repeated once with batch size 4,
   and the full run then uses that batch; any other failure stops there.
7. After a disconnect, run sections 1 to 9 again in order (the smoke test included), then the training
   cell. Training resumes from the newest checkpoint only when `USE_DRIVE = True`, because a new Colab
   runtime wipes `/content`. A resume keeps the trained KG query heads and continues the learning-rate
   schedule from the saved step; AdamW's moment estimates restart, because AtlasKV does not save them.
   Each resume step is recorded in `resume_steps.json` and in `summary.json`.
8. Both evaluation modes load the trained model as AtlasKV (`--use_kg`) with seed 0, so eval.py makes
   the same 100 draws of held-out items for both. The draw is with replacement, so an item can come
   twice; `kb` holds every draw as knowledge tokens, `icl` puts every draw in the prompt, and each draw
   is asked once. Scoring stops unless both transcripts
   hold 100 answers to the same items in the same order and every answer is a test item.
9. Every `python -m evaluation.kg` run rewrites `evaluation/kg/results.md`, so the AtlasKV numbers go in
   their own file. Copy `/content/eval/summary.json` into `evaluation/kg/atlaskv_results.md` as a short
   table with the date: n, exact_match, value_found and rouge_l for `kb` and `icl`, the sampling line,
   the SovereignFin-3M and AtlasKV commits, the batch, the smoke test's peak GPU memory and the resume
   steps. Report the run either way, whichever scores higher.

Expected cost (an estimate, not run): about 9-11 GB of GPU memory and 3.5-7 hours for 3000 steps.

## Checked without a GPU

- Every patch target and its count, against AtlasKV 61e3abc. On CPU with a small Llama whose config
  says bfloat16: with the patches the model loads with float32 weights (bfloat16 without them) and runs
  a forward pass with a random knowledge base; a resume keeps a trained KG query head and moves the
  learning-rate schedule to the resumed step; a save deletes the older checkpoint pair and keeps it
  when the save fails; the token is read from the environment and masked in the printed arguments;
  the KBLaM configuration that resume loads keeps the AtlasKV fields.
- The notebook's data check, command runner, smoke-test fallback, float32 check, evaluation arguments
  and scoring are tested offline in `atlas_kv/tests/`.
- Not yet run: anything on a GPU (memory, speed, Colab's driver with the torch pin), the Drive bin.

## Limits

Knowledge tokens have a fixed length, so exact names and numbers can be lost. The graph holds only
categorical and relational facts; numeric facts stay with SQL and retrieval.
