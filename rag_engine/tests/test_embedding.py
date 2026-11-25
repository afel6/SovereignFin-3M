"""embedding: token windows, offline model loading and the import-time contract."""

import subprocess
import sys
from pathlib import Path

import pytest

from rag_engine import api, embedding

ROOT = Path(__file__).resolve().parents[2]
SUBPROCESS_GUARD_S = 120


def _tokens(count: int) -> tuple[str, list[tuple[int, int]]]:
    words = [f"w{i}" for i in range(count)]
    offsets, pos = [], 0
    for word in words:
        offsets.append((pos, pos + len(word)))
        pos += len(word) + 1
    return " ".join(words), offsets


@pytest.mark.parametrize("count", [1, embedding.WINDOW_TOKENS - 1, embedding.WINDOW_TOKENS])
def test_short_text_is_one_unchanged_window(count):
    """Catches splitting (or trimming) a text that already fits one window."""
    text, offsets = _tokens(count)
    assert embedding.token_windows(text, offsets) == [text]


def test_long_text_windows_overlap_and_cover():
    """Catches a wrong window size, step, start, end or an uncovered token."""
    count = 1200
    text, offsets = _tokens(count)
    windows = embedding.token_windows(text, offsets)
    step = embedding.WINDOW_TOKENS - embedding.WINDOW_OVERLAP_TOKENS

    assert text.startswith(windows[0])
    assert text.endswith(windows[-1])
    covered = set()
    for number, window in enumerate(windows):
        words = window.split()
        assert len(words) <= embedding.WINDOW_TOKENS
        assert words[0] == f"w{number * step}"
        covered.update(int(w[1:]) for w in words)
    assert covered == set(range(count))
    assert windows[-1].split()[-1] == f"w{count - 1}"


def test_empty_cache_reports_models_missing_without_network(tmp_path, block_network):
    """Catches a loader that tries to download or leaks a library error offline."""
    with pytest.raises(embedding.RetrievalError) as err:
        embedding.FastEmbedder(cache_dir=tmp_path, local_files_only=True)
    assert str(err.value) == embedding.MODELS_MISSING
    assert block_network == []


def test_default_paths_are_anchored_to_the_repository():
    """Catches model and dataset paths that depend on the working folder."""
    assert embedding.MODEL_CACHE_DIR == ROOT / "data" / "models"
    assert api.DEFAULT_CLEANED == ROOT / "data" / "processed" / "cleaned_10k_reports.parquet"


def test_missing_model_folder_is_not_created(tmp_path, monkeypatch, block_network):
    """Catches a loader that creates the model folder in the working folder."""
    monkeypatch.chdir(tmp_path)
    with pytest.raises(embedding.RetrievalError) as err:
        embedding.FastEmbedder(cache_dir=tmp_path / "data" / "models", local_files_only=True)
    assert str(err.value) == embedding.MODELS_MISSING
    assert list(tmp_path.iterdir()) == []


def test_api_imports_with_only_pydantic():
    """Catches a heavy import at module level of rag_engine.api."""
    code = (
        "import sys\n"
        "for name in ('qdrant_client', 'fastembed', 'pandas', 'pyarrow'):\n"
        "    sys.modules[name] = None\n"
        "import rag_engine.api\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=SUBPROCESS_GUARD_S,
    )
    assert done.returncode == 0, done.stderr[-500:]
