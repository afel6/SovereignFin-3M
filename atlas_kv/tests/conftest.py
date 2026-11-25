"""Fixtures shared by the knowledge-graph lookup tests."""

import pytest

from atlas_kv import index
from atlas_kv.tests.build_fakes import FakeEmbedder


@pytest.fixture
def kg(tmp_path, monkeypatch):
    """An empty KG dir plus a fake embedder answering [1, 0]; cache cleared around the test."""
    kg_dir = tmp_path / "kg"
    kg_dir.mkdir()
    fake = FakeEmbedder([1.0, 0.0])
    monkeypatch.setattr(index, "KG_DIR", kg_dir)
    monkeypatch.setattr(index, "embedder", lambda: fake)
    index.clear_cache()
    yield kg_dir, fake
    index.clear_cache()
