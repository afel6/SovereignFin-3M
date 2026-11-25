"""Structure tests for notebooks/atlaskv_colab.ipynb (the AtlasKV Colab experiment)."""

import json
import re
from pathlib import Path

import pytest

NOTEBOOK = Path(__file__).resolve().parents[2] / "notebooks" / "atlaskv_colab.ipynb"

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


def src(cell):
    s = cell["source"]
    return s if isinstance(s, str) else "".join(s)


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
