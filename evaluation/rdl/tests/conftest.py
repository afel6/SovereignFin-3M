"""Fixtures shared by the rdl evaluation tests: one evaluate() run on the fixture data."""

import pytest

from evaluation.rdl import run
from rdl_engine.data import load_labels, load_tables
from rdl_engine.dataset import build_splits
from rdl_engine.gnn import GnnConfig
from rdl_engine.tests.fixture_data import write_fixture

SMALL = run.EvalConfig(
    seeds=(0, 1),
    gnn=GnnConfig(hidden=8, epochs=3, eval_every=1),
    bootstrap_samples=20,
    raw_gnn=GnnConfig(hidden=8, epochs=3, eval_every=1),
)


@pytest.fixture(scope="session")
def small_config():
    return SMALL


@pytest.fixture(scope="session")
def fixture(tmp_path_factory):
    return write_fixture(tmp_path_factory.mktemp("rdl_eval"))


@pytest.fixture(scope="session")
def results(fixture):
    return run.evaluate(fixture.data_dir, SMALL)


@pytest.fixture(scope="session")
def splits(fixture):
    return build_splits(load_tables(fixture.data_dir), load_labels(fixture.data_dir))


@pytest.fixture(scope="session")
def target_split(splits):
    return splits["test"]
