"""Structure and behaviour tests for the AtlasKV Colab notebook, apart from its patches."""

import ast
import hashlib
import json
import os
import re
import sys
from pathlib import Path

import pandas as pd
import pytest

import atlas_kv.kg2kv
from atlas_kv.tests.notebook_cells import NOTEBOOK, _trees, cell_with, load, src
from data_pipeline.synth.generator import SynthData
from data_pipeline.synth.output import write_outputs

REQUIRED = [
    "61e3abc1fb09fbfb426cfc847c4c26c5e94bcaeb",
    "unsloth/Llama-3.2-1B-Instruct",
    "transformers==4.46.0",
    "datasets==3.2.0",
    "3.11",
    "torch.float32",
    "PADDING_VALUE",
    "max_memory_allocated",
    "--total_steps",
    "--model_dir_to_resume",
    "--use_kg",
    "data_pipeline.synth",
    "manifest.json",
    "kg2kv",
    "eval_mode",
    "icl",
    "exact_match",
    "rouge_l",
    "CUDA_VISIBLE_DEVICES",
    "WANDB_MODE",
]


@pytest.fixture(scope="module")
def nb():
    return json.loads(NOTEBOOK.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def code_cells(nb):
    return [c for c in nb["cells"] if c["cell_type"] == "code"]


@pytest.fixture(scope="module")
def code(code_cells):
    return "\n".join(src(c) for c in code_cells)


def test_notebook_shape(nb, code_cells):
    """Fails if the file is not an nbformat 4 notebook with enough code and a text cell."""
    assert nb["nbformat"] == 4
    assert len(code_cells) >= 8
    assert any(c["cell_type"] == "markdown" for c in nb["cells"])


def test_every_code_cell_compiles(code_cells):
    """Fails if a cell is not valid Python (for example a shell line starting with ! or %)."""
    for i, cell in enumerate(code_cells):
        compile(src(cell), f"cell{i}", "exec")


def test_no_shell_or_magic_lines(code_cells):
    """Fails if a code line starts with ! or % instead of going through subprocess."""
    for cell in code_cells:
        for line in src(cell).splitlines():
            assert not line.lstrip().startswith(("!", "%")), line


def test_no_saved_outputs(code_cells):
    """Fails if a run's outputs or execution counts are committed."""
    for cell in code_cells:
        assert cell["outputs"] == []
        assert cell["execution_count"] is None


@pytest.mark.parametrize("needle", REQUIRED)
def test_required_text_present(code, needle):
    """Fails if the experiment step behind this text is missing from the code cells."""
    assert needle in code


def test_token_read_from_colab_secrets_and_none_embedded(code):
    """Fails if the token is not read via userdata or a key-shaped string is embedded."""
    assert "userdata.get" in code
    assert re.search("hf" + "_" + "[A-Za-z0-9]{20,}", code) is None


def test_smoke_run_of_50_steps(code):
    """Fails if there is no 50-step smoke run before the full training."""
    assert re.search(r"SMOKE_STEPS\s*=\s*50", code) or re.search(r"--total_steps\D{0,10}50", code)


def test_batch_fallback_to_4(code):
    """Fails if no batch-size fallback to 4 exists for out-of-memory runs."""
    assert re.search(r"FALLBACK_B\s*=\s*4", code) or re.search(r"--B\D{0,10}4", code)


def failed(cls, output, returncode=1):
    err = cls.__new__(cls)
    err.returncode, err.output = returncode, output
    return err


# ---------------------------------------------------------------- settings


def test_repo_ref_is_main_and_comment_names_kg2kv(code):
    """Fails if REPO_REF is not "main" or its comment keeps the old "the branch that holds"."""
    assert load("REPO_REF")["REPO_REF"] == "main"
    line = next(x for x in code.splitlines() if x.startswith("REPO_REF"))
    comment = line.partition("#")[2]
    assert "kg2kv" in comment
    assert "the branch that holds" not in comment


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("TORCH_PIN", "torch==2.5.1"),
        ("EVAL_ITEMS", 100),
        ("EVAL_SEED", 0),
        ("BATCH", 10),
        ("FALLBACK_B", 4),
        ("OOM_TEXT", "CUDA out of memory"),
        ("DTYPE_LINE", "model dtypes: ['torch.float32']"),
        (
            "KG2KV_MISSING",
            "this branch has no atlas_kv/kg2kv.py; set REPO_REF to a branch that has it",
        ),
    ],
)
def test_settings_constants(name, value):
    """Fails if a settings constant is missing or holds another value than the settings need."""
    assert load(name)[name] == value


@pytest.mark.parametrize("name", ["NO_GPU_IN_VENV", "NOT_FLOAT32"])
def test_message_constants_are_one_line(name):
    """Fails if a stop message is not a one-line str (NO_GPU_IN_VENV must mention the GPU)."""
    text = load(name)[name]
    assert isinstance(text, str) and text and "\n" not in text
    assert name != "NO_GPU_IN_VENV" or "gpu" in text.lower()


# ---------------------------------------------------------------- command runner


# The words are joined in the child, so they appear in its output but not in its arguments.
CHILD = "import sys; print('al' + 'pha'); print('be' + 'ta', file=sys.stderr); sys.stdout.flush()"
CHILD_FAIL = CHILD + "; sys.exit(3)"


def test_run_returns_and_streams_merged_output(capsys):
    """Fails if run drops stderr, returns nothing, or does not print the output and a label."""
    out = load("CommandFailed", "run")["run"]([sys.executable, "-c", CHILD])
    assert "alpha" in out and "beta" in out
    shown = capsys.readouterr().out
    assert "[run] " + Path(sys.executable).name in shown
    assert "alpha" in shown and "beta" in shown


def test_run_nonzero_exit_raises_command_failed_with_output():
    """Fails if the exit code is lost, the output is not kept, or str(err) leaks the output."""
    ns = load("CommandFailed", "run")
    with pytest.raises(ns["CommandFailed"]) as info:
        ns["run"]([sys.executable, "-c", CHILD_FAIL])
    err = info.value
    assert isinstance(err, RuntimeError) and err.returncode == 3
    assert "alpha" in err.output and "beta" in err.output
    assert str(err).endswith("failed with exit code 3")
    assert "alpha" not in str(err) and "beta" not in str(err)


# ---------------------------------------------------------------- kg2kv check


def test_require_kg2kv_stops_when_file_missing_or_a_folder(tmp_path):
    """Fails if a missing file (or a folder named kg2kv.py) does not stop with KG2KV_MISSING."""
    ns = load("require_kg2kv", "KG2KV_MISSING")
    with pytest.raises(SystemExit) as info:
        ns["require_kg2kv"](tmp_path)
    assert info.value.code == ns["KG2KV_MISSING"]
    (tmp_path / "atlas_kv" / "kg2kv.py").mkdir(parents=True)
    with pytest.raises(SystemExit):
        ns["require_kg2kv"](tmp_path)


def test_require_kg2kv_passes_when_file_present(tmp_path):
    """Fails if a present file still stops or returns something."""
    (tmp_path / "atlas_kv").mkdir()
    (tmp_path / "atlas_kv" / "kg2kv.py").write_text("x = 1\n", encoding="utf-8")
    assert load("require_kg2kv", "KG2KV_MISSING")["require_kg2kv"](tmp_path) is None


def test_clone_cell_checks_kg2kv_before_synth_and_prints_sha(code_cells):
    """Fails if the check runs after data_pipeline.synth, or the cloned commit is not read."""
    cell = cell_with(code_cells, "require_kg2kv(REPO_DIR)")
    assert cell.index('"clone"') < cell.index("require_kg2kv(REPO_DIR)")
    assert cell.index("require_kg2kv(REPO_DIR)") < cell.index("data_pipeline.synth")
    assert "rev-parse" in cell and "REPO_SHA" in cell


# ---------------------------------------------------------------- data check


@pytest.fixture
def data_dirs(tmp_path):
    frame = pd.DataFrame({"id": [1, 2], "name": ["a", "b"]})
    data = SynthData(companies=frame, vendors=frame, transactions=frame, labels=frame)
    data_dir = tmp_path / "data"
    write_outputs(data, data_dir)
    names = ["companies.csv", "vendors.csv", "transactions.csv", "labels/transaction_labels.csv"]
    sums = {n: hashlib.sha256((data_dir / n).read_bytes()).hexdigest() for n in names}
    tests = tmp_path / "repo" / "data_pipeline" / "tests"
    tests.mkdir(parents=True)
    (tests / "test_synth.py").write_text(f"EXPECTED_SHA256 = {sums!r}\n", encoding="utf-8")
    return tmp_path / "repo", data_dir


def edit_manifest(data_dir, edit):
    path = data_dir / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    edit(manifest["files"])
    path.write_text(json.dumps(manifest), encoding="utf-8")


def test_check_data_returns_count_of_checked_files(data_dirs):
    """Fails if good data stops, or the number of files checked is not returned."""
    assert load("check_data")["check_data"](*data_dirs) == 4


def test_check_data_stops_on_changed_manifest_hash(data_dirs):
    """Fails if the manifest entry is compared as a dict, or its sha256 is not checked."""
    edit_manifest(data_dirs[1], lambda f: f["vendors.csv"].update(sha256="0" * 64))
    with pytest.raises(SystemExit, match=re.escape("vendors.csv")):
        load("check_data")["check_data"](*data_dirs)


def test_check_data_stops_on_changed_csv_byte(data_dirs):
    """Fails if the CSV bytes are not hashed against the committed value."""
    with (data_dirs[1] / "vendors.csv").open("ab") as f:
        f.write(b"x")
    with pytest.raises(SystemExit, match=re.escape("vendors.csv")):
        load("check_data")["check_data"](*data_dirs)


def test_check_data_stops_on_missing_manifest_entry(data_dirs):
    """Fails if a file without a manifest entry passes or ends in a KeyError."""
    edit_manifest(data_dirs[1], lambda f: f.pop("vendors.csv"))
    with pytest.raises(SystemExit, match=re.escape("vendors.csv")):
        load("check_data")["check_data"](*data_dirs)


# ---------------------------------------------------------------- GPU check in the venv


@pytest.mark.parametrize("available", [False, True])
def test_require_venv_cuda_follows_torch_cuda(tmp_path, available):
    """Fails if the venv's own torch.cuda.is_available() does not decide stop or pass."""
    pkg = tmp_path / "fake" / "torch"
    pkg.mkdir(parents=True)
    body = f"class cuda:\n    @staticmethod\n    def is_available():\n        return {available}\n"
    (pkg / "__init__.py").write_text(body, encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(tmp_path / "fake")}
    ns = load("require_venv_cuda", "NO_GPU_IN_VENV")
    if available:
        assert ns["require_venv_cuda"](sys.executable, env) is None
    else:
        with pytest.raises(SystemExit) as info:
            ns["require_venv_cuda"](sys.executable, env)
        assert info.value.code == ns["NO_GPU_IN_VENV"]


def test_install_cell_pins_torch_then_checks_cuda(code_cells):
    """Fails if TORCH_PIN is missing from the install call or the check runs before it."""
    tree = ast.parse(cell_with(code_cells, "require_venv_cuda("))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]

    def has(call, pred):
        return any(pred(n) for n in ast.walk(call))

    installs = [
        c
        for c in calls
        if has(c, lambda n: isinstance(n, ast.Constant) and n.value == "install")
        and has(c, lambda n: isinstance(n, ast.Name) and n.id == "TORCH_PIN")
    ]
    assert installs, "no install call holds TORCH_PIN"
    check = next(c for c in calls if getattr(c.func, "id", "") == "require_venv_cuda")
    assert check.lineno > min(c.end_lineno for c in installs)


# ---------------------------------------------------------------- training arguments and token


def test_train_args_keeps_token_out_and_adds_resume(tmp_path):
    """Fails if the token or --hf_token is in the list, or resume_dir adds no resume flags."""
    token = "hf" + "_" + "C" * 24
    ns = load(
        "train_args",
        HF_TOKEN=token,
        KV_DIR=tmp_path,
        MODEL="m",
        ENCODER="e",
        GRAD_ACCUM=1,
        SAVE_DIR=tmp_path,
    )
    plain = ns["train_args"](50, 10)
    resumed = ns["train_args"](50, 10, tmp_path / "ck")
    for args in (plain, resumed):
        assert token not in args and "--hf_token" not in args
    assert "--model_dir_to_resume" not in plain
    assert resumed[-2:] == ["--model_dir_to_resume", str(tmp_path / "ck")]


def test_token_only_reaches_train_through_env_vars():
    """Fails if a list, tuple or set holds HF_TOKEN, or AKV_ENV_VARS["HF_TOKEN"] is not set."""
    nodes = [n for tree in _trees() for n in ast.walk(tree)]
    for node in nodes:
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            names = [x.id for x in ast.walk(node) if isinstance(x, ast.Name)]
            assert "HF_TOKEN" not in names, ast.unparse(node)
    assert any(
        isinstance(n, ast.Assign)
        and ast.unparse(n.targets[0]) == "AKV_ENV_VARS['HF_TOKEN']"
        and ast.unparse(n.value) == "HF_TOKEN"
        for n in nodes
    )


# ---------------------------------------------------------------- smoke test


OOM = "torch.OutOfMemoryError: CUDA out of memory. Tried to allocate 2.00 GiB"
DTYPE_ERR = "RuntimeError: expected m1 and m2 to have the same dtype"
SMOKE_GLOBALS = {"BATCH": 10, "FALLBACK_B": 4, "OOM_TEXT": "CUDA out of memory"}


def run_fallback(behave):
    """Run smoke_with_fallback on a fake run_smoke; behave(CommandFailed, batch) -> output."""
    ns = load("CommandFailed", "smoke_with_fallback", **SMOKE_GLOBALS)
    calls = []

    def run_smoke(batch):
        calls.append(batch)
        return behave(ns["CommandFailed"], batch)

    try:
        return ns["smoke_with_fallback"](run_smoke), calls
    except ns["CommandFailed"] as err:
        return err, calls


def oom_then_ok(cf, batch):
    if batch == 10:
        raise failed(cf, OOM)
    return "out2"


def always_dtype_error(cf, batch):
    raise failed(cf, DTYPE_ERR)


def test_smoke_success_runs_once_at_batch():
    """Fails if a good first run is repeated or returns another batch."""
    assert run_fallback(lambda cf, b: "out") == ((10, "out"), [10])


def test_smoke_oom_retries_with_fallback_batch(capsys):
    """Fails if an out-of-memory failure is not retried at FALLBACK_B, or prints no line."""
    assert run_fallback(oom_then_ok) == ((4, "out2"), [10, 4])
    assert len(capsys.readouterr().out.strip().splitlines()) == 1


def test_smoke_other_failure_is_reraised_without_retry():
    """Fails if a dtype error is retried at the fallback batch or swallowed."""
    err, calls = run_fallback(always_dtype_error)
    assert calls == [10] and err.output == DTYPE_ERR


@pytest.mark.parametrize(
    ("output", "ok"),
    [
        ("log\nmodel dtypes: ['torch.float32']\nmore\n", True),
        ("model dtypes: ['torch.bfloat16', 'torch.float32']\n", False),
        ("prefix model dtypes: ['torch.float32']\n", False),
        ("no dtype line at all\n", False),
    ],
)
def test_check_float32_needs_the_exact_line(output, ok):
    """Fails if check_float32 matches a part of a line, or accepts output without the line."""
    ns = load("check_float32", "DTYPE_LINE", "NOT_FLOAT32")
    ns["DTYPE_LINE"] = "model dtypes: ['torch.float32']"
    if ok:
        assert ns["check_float32"](output) is None
    else:
        with pytest.raises(SystemExit) as info:
            ns["check_float32"](output)
        assert info.value.code == ns["NOT_FLOAT32"]


def test_cells_call_smoke_check_and_record_resume(code):
    """Fails if the smoke or training cell never calls the checks or records the resume."""
    for call in ("smoke_with_fallback", "check_float32", "record_resume"):
        assert re.search(rf"(?<!def ){call}\(", code), call


# ---------------------------------------------------------------- resume


def test_record_resume_appends_to_json_list(tmp_path):
    """Fails if the list is overwritten, not returned, or not stored in resume_steps.json."""
    record = load("record_resume")["record_resume"]
    assert record(tmp_path, 500) == [500]
    assert record(tmp_path, 1000) == [500, 1000]
    saved = json.loads((tmp_path / "resume_steps.json").read_text(encoding="utf-8"))
    assert saved == [500, 1000]


def save_step(save_dir, step, complete):
    """Write a step folder as AtlasKV's save does; a cut-off save lacks the files written last."""
    folder = save_dir / f"X_step_{step}"
    encoder = save_dir / f"X_step_{step}_encoder"
    folder.mkdir()
    encoder.mkdir()
    (folder / "model.safetensors").write_text("m", encoding="utf-8")
    if complete:
        (encoder / "encoder.pt").write_text("e", encoding="utf-8")
        (folder / "kb_config_explicit.json").write_text("{}", encoding="utf-8")
    return folder


def test_prepare_resume_takes_newest_complete_checkpoint_and_deletes_nothing(tmp_path):
    """Fails if a cut-off newest save is chosen, or the last complete checkpoint is deleted."""
    done = save_step(tmp_path, 500, complete=True)
    cut = save_step(tmp_path, 1000, complete=False)
    ns = load("STEP_DIR", "step_folders", "prepare_resume", SAVE_DIR=tmp_path)
    assert ns["prepare_resume"]() == done
    assert (done / "encoder.pt").is_file() and (done / "kb_config.json").is_file()
    assert cut.is_dir()


def test_prepare_resume_without_complete_checkpoint(tmp_path):
    """Fails if a folder whose save never finished is offered for resume."""
    save_step(tmp_path, 500, complete=False)
    ns = load("STEP_DIR", "step_folders", "prepare_resume", SAVE_DIR=tmp_path)
    assert ns["prepare_resume"]() is None


# ---------------------------------------------------------------- evaluation arguments


def flag(args, name):
    return args[args.index(name) + 1]


@pytest.mark.parametrize("mode", ["kb", "icl"])
def test_eval_args_holds_use_kg_seed_and_sizes(mode):
    """Fails if --use_kg, the seed or the sample and kb sizes are missing in either mode."""
    ns = load(
        "eval_args", EVAL_SEED=0, EVAL_ITEMS=100, KV_DIR="kv", MODEL="m", ENCODER="e", EVAL_DIR="ev"
    )
    args = ns["eval_args"](mode, "md", "enc", "keys", "vals")
    assert args[:4] == ["experiments/eval.py", "generation", "--eval_mode", mode]
    assert "--use_kg" in args
    assert flag(args, "--seed") == "0"
    assert flag(args, "--sample_size") == "100"
    assert flag(args, "--kb_size") == "100"
    assert {"md", "enc", "keys", "vals"} <= set(map(str, args))


def test_eval_cell_builds_commands_with_eval_args(code):
    """Fails if the eval cell still builds its own command list instead of using eval_args."""
    assert re.search(r"(?<!def )eval_args\(", code)
    assert code.count('"experiments/eval.py"') == 1


# ---------------------------------------------------------------- scoring


def block(pairs):
    return "".join(f"Model output: {a}\nTrue answer: {b}\n-------\n" for a, b in pairs)


ANSWERS = ["A1", "A2", "A3"]
VALUES = {a: {a.lower()} for a in ANSWERS}


def score_modes(kb, icl):
    ns = load("score_modes", kg2kv=atlas_kv.kg2kv, EVAL_ITEMS=3)
    return ns["score_modes"]({"kb": block(kb), "icl": block(icl)}, VALUES)


def test_score_modes_scores_each_mode_on_the_same_items():
    """Fails if one mode's pairs are scored for both, or the dict lacks a mode."""
    kb = [(a, a) for a in ANSWERS]
    result = score_modes(kb, [("wrong", a) for a in ANSWERS])
    assert set(result) == {"kb", "icl"}
    assert result["kb"]["exact_match"] == 1.0 and result["icl"]["exact_match"] == 0.0
    assert result["kb"]["n"] == 3.0


def test_score_modes_rejects_other_item_order():
    """Fails if icl in another order than kb is accepted."""
    kb = [(a, a) for a in ANSWERS]
    with pytest.raises(ValueError):
        score_modes(kb, list(reversed(kb)))


def test_score_modes_rejects_wrong_pair_count():
    """Fails if a mode with 2 pairs instead of EVAL_ITEMS is accepted."""
    kb = [(a, a) for a in ANSWERS]
    with pytest.raises(ValueError):
        score_modes(kb, kb[:2])


def test_results_table_states_n_draw_seed_and_same_items():
    """Fails if the table omits a mode row, n, the draw with replacement, the seed or the order."""
    ns = load("results_table", EVAL_ITEMS=37, EVAL_SEED=4242)
    row = {"n": 37.0, "exact_match": 0.5, "value_found": 0.25, "rouge_l": 0.75}
    text = ns["results_table"]({"kb": row, "icl": row}, 1234)
    for needle in ("kb", "icl", "37", "1234", "4242", "with replacement"):
        assert needle in text
    assert "the same items in the same order" in text


# ---------------------------------------------------------------- markdown


def test_training_markdown_explains_resume(nb):
    """Fails if the text before the training code lacks the rerun, bin, AdamW or pruning notes."""
    cells = nb["cells"]
    train = next(i for i, c in enumerate(cells) if "train_args(TOTAL_STEPS" in src(c))
    text = next(src(c) for c in reversed(cells[:train]) if c["cell_type"] == "markdown")
    for needle in ("sections 1 to 9", "bin", "AdamW", "after each save"):
        assert needle in text
