"""Fixtures shared by the rdl_engine tests: the tiny fixture data written and loaded."""

import pytest

from rdl_engine.data import load_labels, load_tables
from rdl_engine.tests.fixture_data import write_fixture


@pytest.fixture
def fx(tmp_path):
    return write_fixture(tmp_path)


@pytest.fixture
def tables(fx):
    return load_tables(fx.data_dir)


@pytest.fixture
def labels(fx):
    return load_labels(fx.data_dir)
