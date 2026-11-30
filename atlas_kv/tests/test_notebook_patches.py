"""Tests for the notebook's source patches and the checkpoint hooks it writes."""

import argparse
import os
import re
import sys
import textwrap
import types
from pathlib import Path

import pytest

from atlas_kv.tests.notebook_cells import code_text, load

PATCH_PATHS = {
    "T": ("experiments", "train.py"),
    "L": ("src", "atlaskv", "models", "llama3_model.py"),
    "E": ("src", "atlaskv", "kb_encoder.py"),
}
SAVE_EVERY = 500


def patches(tmp_path):
    paths = {k: tmp_path.joinpath(*v) for k, v in PATCH_PATHS.items()}
    return load(
        "PATCHES",
        AKV_DIR=tmp_path,
        SAVE_EVERY=SAVE_EVERY,
        TRAIN_PY=paths["T"],
        LLAMA3_PY=paths["L"],
        ENCODER_PY=paths["E"],
    )["PATCHES"]


def patch_entry(old, tmp_path):
    hits = [e for e in patches(tmp_path) if e[1] == old]
    assert len(hits) == 1, f"PATCHES has no single entry for {old!r}"
    return tuple(hits[0])


LINE5 = (
    "    model = ModelFactory.create_model(model_spec, args.llm_type, args.use_kg, device, "
    "args.hf_token)\n"
)
LINE7 = (
    "    trainer = ModelTrainer(model, retriever, tokenizer, config, device, "
    "args.model_save_dir, llm_ckpt_name)\n"
)
LINE9 = "                    f.write(kb_config.to_json_string())\n"
LINE10 = "from atlaskv.kb_encoder import KBEncoder\n"
ROWS = [
    (1, "T", "torch_dtype=torch.bfloat16", "torch_dtype=torch.float32", 2),
    (2, "T", "save_period=1000", f"save_period={SAVE_EVERY}", 1),
    (
        3,
        "T",
        '    parser.add_argument("--hf_token", type=str, default=None)\n',
        '    parser.add_argument("--hf_token", type=str, default=os.environ.get("HF_TOKEN"))\n',
        1,
    ),
    (4, "T", "    print(vars(args))\n", '    print({**vars(args), "hf_token": "***"})\n', 1),
    (
        5,
        "T",
        LINE5,
        LINE5 + '    print("model dtypes:", sorted({str(p.dtype) for p in model.parameters()}))\n',
        1,
    ),
    (
        6,
        "T",
        "                        param.copy_(old_weight)\n",
        '                        if not getattr(self.config, "resumed_step", 0):\n'
        "                            param.copy_(old_weight)\n",
        2,
    ),
    (7, "T", LINE7, "    config.resumed_step = resumed_step\n" + LINE7, 1),
    (
        8,
        "T",
        "        start_step = resumed_step\n",
        "        start_step = resumed_step\n"
        "        fast_forward(self.scheduler, resumed_step if self.config.use_lr_decay else 0)\n",
        1,
    ),
    (
        9,
        "T",
        LINE9,
        LINE9 + "                prune_checkpoints(self.output_dir, model_ckpt_name)\n",
        1,
    ),
    (
        10,
        "T",
        LINE10,
        "from atlaskv.colab_hooks import fast_forward, prune_checkpoints\n" + LINE10,
        1,
    ),
    (
        11,
        "L",
        "PADDING_VALUE = torch.finfo(torch.bfloat16).min",
        "PADDING_VALUE = torch.finfo(torch.float32).min",
        1,
    ),
    (
        12,
        "L",
        "base_model_name_or_path, torch_dtype=config.torch_dtype",
        "base_model_name_or_path, torch_dtype=torch.float32",
        2,
    ),
    (13, "E", ".bfloat16()", ".float()", 5),
    (14, "E", "dtype=torch.bfloat16", "dtype=torch.float32", 2),
]


def test_patches_shape_and_applied_with_patch():
    """Fails if an entry is not (path, old, new, int count >= 1), a row is missing, or unused."""
    entries = patches(Path("x"))
    assert len(entries) == len(ROWS)
    for entry in entries:
        assert len(entry) == 4
        assert type(entry[3]) is int and entry[3] >= 1
    assert re.search(r"for\s.+\sin\s+PATCHES", code_text())


def test_patch_target_paths(tmp_path):
    """Fails if TRAIN_PY, LLAMA3_PY or ENCODER_PY point to another AtlasKV file."""
    ns = load("TRAIN_PY", "LLAMA3_PY", "ENCODER_PY", AKV_DIR=tmp_path)
    assert ns["TRAIN_PY"] == tmp_path.joinpath(*PATCH_PATHS["T"])
    assert ns["LLAMA3_PY"] == tmp_path.joinpath(*PATCH_PATHS["L"])
    assert ns["ENCODER_PY"] == tmp_path.joinpath(*PATCH_PATHS["E"])


@pytest.mark.parametrize("row", ROWS, ids=[str(r[0]) for r in ROWS])
def test_patch_row_matches_atlaskv_target(row, tmp_path):
    """Fails if a row's file, old text, new text or count differs from AtlasKV 61e3abc."""
    _, key, old, new, count = row
    path, got_old, got_new, got_count = patch_entry(old, tmp_path)
    assert Path(path) == tmp_path.joinpath(*PATCH_PATHS[key])
    assert (got_old, got_new, got_count) == (old, new, count)


def test_patch_replaces_all_when_count_matches(tmp_path):
    """Fails if only the first occurrence is replaced or a matching count is refused."""
    target = tmp_path / "f.py"
    target.write_bytes(b"aXbXc\n")
    load("patch")["patch"](target, "X", "Y", 2)
    assert target.read_bytes() == b"aYbYc\n"


@pytest.mark.parametrize("count", [1, 3])
def test_patch_refuses_other_count_and_leaves_file(tmp_path, count):
    """Fails if a count that differs from the occurrences is accepted or the file is changed."""
    target = tmp_path / "f.py"
    target.write_bytes(b"aXbXc\n")
    with pytest.raises((SystemExit, AssertionError)):
        load("patch")["patch"](target, "X", "Y", count)
    assert target.read_bytes() == b"aXbXc\n"


def test_hooks_path_and_source_compiles(tmp_path):
    """Fails if HOOKS_SOURCE is not valid Python or HOOKS_PY is not under AKV_DIR/src/atlaskv."""
    ns = load("HOOKS_SOURCE", "HOOKS_PY", AKV_DIR=tmp_path)
    compile(ns["HOOKS_SOURCE"], "hooks", "exec")
    assert ns["HOOKS_PY"] == tmp_path / "src" / "atlaskv" / "colab_hooks.py"


def run_added(row_no, tmp_path, ns, whole=False):
    """Exec the text a row adds (all of its new text when whole), dedented, in ns."""
    old, new = ROWS[row_no - 1][2:4]
    entry_new = patch_entry(old, tmp_path)[2]
    exec(textwrap.dedent(entry_new if whole else entry_new[len(old) :]), ns)


def stub_model(*dtypes):
    params = [types.SimpleNamespace(dtype=d) for d in dtypes]
    return types.SimpleNamespace(parameters=lambda: iter(params))


def test_row5_prints_dtype_line_for_float32(tmp_path, capsys):
    """Fails if the inserted print is not exactly DTYPE_LINE for float32 parameters."""
    run_added(5, tmp_path, {"model": stub_model("torch.float32", "torch.float32")})
    assert capsys.readouterr().out == "model dtypes: ['torch.float32']\n"


def test_row5_print_exposes_a_bfloat16_parameter(tmp_path, capsys):
    """Fails if one bfloat16 parameter does not change the line so check_float32 refuses."""
    run_added(5, tmp_path, {"model": stub_model("torch.float32", "torch.bfloat16")})
    out = capsys.readouterr().out
    ns = load("check_float32", "DTYPE_LINE", "NOT_FLOAT32")
    assert out.strip() != ns["DTYPE_LINE"]
    with pytest.raises(SystemExit) as info:
        ns["check_float32"]("noise\n" + out)
    assert info.value.code == ns["NOT_FLOAT32"]


def test_row4_prints_args_without_the_token(tmp_path, capsys):
    """Fails if the printed arguments hold the token or no longer show the other arguments."""
    token = "hf" + "_" + "A" * 24
    run_added(4, tmp_path, {"args": argparse.Namespace(hf_token=token, lr=1)}, whole=True)
    out = capsys.readouterr().out
    assert "***" in out and token not in out and "'lr': 1" in out


def test_row3_token_default_comes_from_environment(tmp_path, monkeypatch):
    """Fails if --hf_token does not default to the HF_TOKEN environment value."""
    token = "hf" + "_" + "B" * 24
    monkeypatch.setenv("HF_TOKEN", token)
    parser = argparse.ArgumentParser()
    run_added(3, tmp_path, {"parser": parser, "os": os}, whole=True)
    assert parser.parse_args([]).hf_token == token


class Param:
    def __init__(self):
        self.calls = []

    def copy_(self, weight):
        self.calls.append(weight)


@pytest.mark.parametrize(
    ("config", "copies"),
    [
        (types.SimpleNamespace(resumed_step=500), 0),
        (types.SimpleNamespace(resumed_step=0), 1),
        (types.SimpleNamespace(), 1),
    ],
    ids=["resumed", "fresh", "no-attribute"],
)
def test_row6_copy_skipped_only_when_resumed(tmp_path, config, copies):
    """Fails if a resume overwrites the weights, or a fresh run (or no attribute) does not copy."""
    param, weight = Param(), object()
    ns = {"self": types.SimpleNamespace(config=config), "param": param, "old_weight": weight}
    run_added(6, tmp_path, ns, whole=True)
    assert param.calls == [weight] * copies


def test_row8_fast_forwards_by_resumed_step_only_with_lr_decay(tmp_path):
    """Fails if the scheduler is advanced without lr decay, or not by the resumed step."""
    seen = []
    for decay in (True, False):
        config = types.SimpleNamespace(use_lr_decay=decay)
        ns = {
            "self": types.SimpleNamespace(scheduler="sched", config=config),
            "resumed_step": 7,
            "fast_forward": lambda s, n: seen.append((s, n)),
        }
        run_added(8, tmp_path, ns)
    assert seen == [("sched", 7), ("sched", 0)]


def test_row9_prunes_after_the_save(tmp_path):
    """Fails if pruning comes before the config write or uses another folder or name."""
    old = ROWS[8][2]
    assert patch_entry(old, tmp_path)[2].startswith(old)
    seen = []
    ns = {
        "self": types.SimpleNamespace(output_dir="out"),
        "model_ckpt_name": "newest",
        "prune_checkpoints": lambda *a: seen.append(a),
    }
    run_added(9, tmp_path, ns)
    assert seen == [("out", "newest")]


def test_row10_imports_both_hooks(tmp_path, monkeypatch):
    """Fails if the import line does not bring in fast_forward and prune_checkpoints."""
    hooks = types.ModuleType("atlaskv.colab_hooks")
    hooks.fast_forward, hooks.prune_checkpoints = print, len
    monkeypatch.setitem(sys.modules, "atlaskv", types.ModuleType("atlaskv"))
    monkeypatch.setitem(sys.modules, "atlaskv.colab_hooks", hooks)
    ns = {}
    new = patch_entry(LINE10, tmp_path)[2]
    exec(new[: -len(LINE10)], ns)
    assert ns["fast_forward"] is print and ns["prune_checkpoints"] is len


def load_hooks():
    ns = {"__name__": "colab_hooks"}
    exec(compile(load("HOOKS_SOURCE")["HOOKS_SOURCE"], "hooks", "exec"), ns)
    return ns


def test_prune_keeps_newest_pair_and_foreign_entries(tmp_path):
    """Fails if it deletes the newest or its encoder, other runs' folders, or plain files."""
    hooks = load_hooks()
    out = tmp_path / "out"
    keep = ["X_step_1000", "X_step_1000_encoder", "Y_step_1", "Y_step_1_encoder"]
    for name in keep + ["X_step_500", "X_step_500_encoder", "X_step_100"]:
        (out / name).mkdir(parents=True)
        (out / name / "w.bin").write_bytes(b"1")
    (out / "X_step_5.txt").write_text("file", encoding="utf-8")
    hooks["prune_checkpoints"](out, out / "X_step_1000")
    assert sorted(p.name for p in out.iterdir()) == sorted(keep + ["X_step_5.txt"])


def test_prune_prefix_is_up_to_the_last_step_marker(tmp_path):
    """Fails if the prefix is cut at the first _step_ so another run's folder is deleted."""
    hooks = load_hooks()
    out = tmp_path / "out"
    for name in ["a_step_b_step_2", "a_step_b_step_1", "a_step_9"]:
        (out / name).mkdir(parents=True)
    hooks["prune_checkpoints"](out, out / "a_step_b_step_2")
    assert sorted(p.name for p in out.iterdir()) == ["a_step_9", "a_step_b_step_2"]


@pytest.mark.parametrize("steps", [3, 0])
def test_fast_forward_steps_the_scheduler(steps):
    """Fails if the scheduler is stepped a number of times other than `steps`."""
    hooks = load_hooks()
    sched = types.SimpleNamespace(n=0)
    sched.step = lambda: setattr(sched, "n", sched.n + 1)
    hooks["fast_forward"](sched, steps)
    assert sched.n == steps
