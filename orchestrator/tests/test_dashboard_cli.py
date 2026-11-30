"""The dashboard snapshot command: bytes, size budget, failures and exit codes."""

import json

import pytest

import atlas_kv.index
from atlas_kv.tests.build_fakes import triple_row
from database.queries import DatabaseUnavailableError
from orchestrator.dashboard import __main__ as cli
from orchestrator.dashboard import shapes
from orchestrator.tests.test_dashboard_shapes import rows_for, write_triples


@pytest.fixture
def env(fake_engines, tmp_path, monkeypatch):
    """Fake database, a small KG file and fixed time and code version."""
    fake_engines.returns["run_named"] = rows_for
    monkeypatch.setattr(atlas_kv.index, "KG_DIR", tmp_path)
    write_triples(tmp_path / "kg_triples.parquet", [triple_row()])
    monkeypatch.setattr(shapes, "_code_version", lambda: "abc123")
    monkeypatch.setattr(shapes, "_now", lambda: "t0")
    return fake_engines


def run(out, capsys):
    """Run the snapshot command; return exit code, stdout and stderr."""
    code = cli.main(["snapshot", "--out", str(out)])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def assert_one_clean_line(err):
    """Exactly one stderr line, and no traceback."""
    assert len(err.strip().splitlines()) == 1
    assert "Traceback" not in err


def test_render_exact_bytes():
    """Catches wrong key order, spacing, escaping of non-ASCII or a missing newline."""
    data = cli.render({"b": 1, "a": "é€", "c": [None]})
    assert data == '{"a":"é€","b":1,"c":[null]}\n'.encode()


def test_render_rejects_nan():
    """Fails if NaN is written into the file."""
    with pytest.raises(ValueError):
        cli.render({"x": float("nan")})


def test_snapshot_writes_file(env, tmp_path, capsys):
    """Catches a snapshot that is not the rendered build, is oversize or prints no line."""
    out = tmp_path / "sub" / "snap.json"
    code, stdout, err = run(out, capsys)
    assert (code, err) == (0, "")
    assert len(stdout.strip().splitlines()) == 1
    data = out.read_bytes()
    assert data == cli.render(shapes.build_snapshot())
    assert len(data) < 2_000_000
    assert json.loads(data)["code_version"] == "abc123"


def test_snapshot_deterministic_apart_from_generated_at(env, tmp_path, capsys, monkeypatch):
    """Catches output that changes between runs on the same data besides generated_at."""
    stamps = iter(["t1", "t2"])
    monkeypatch.setattr(shapes, "_now", lambda: next(stamps))
    first, second = tmp_path / "1.json", tmp_path / "2.json"
    assert run(first, capsys)[0] == 0
    assert run(second, capsys)[0] == 0
    a, b = (json.loads(p.read_bytes()) for p in (first, second))
    assert (a.pop("generated_at"), b.pop("generated_at")) == ("t1", "t2")
    assert a == b


def test_snapshot_over_budget(env, tmp_path, capsys, monkeypatch):
    """Fails if an oversize snapshot is written or reported without exit 1 and one line."""
    big = {"x": "a" * 2_000_001}
    monkeypatch.setattr(shapes, "build_snapshot", lambda: big)
    out = tmp_path / "snap.json"
    code, stdout, err = run(out, capsys)
    assert (code, stdout) == (1, "")
    assert_one_clean_line(err)
    assert not out.exists()


def test_budget_constant():
    """Fails if the snapshot budget is not 2,000,000 bytes."""
    assert cli.MAX_SNAPSHOT_BYTES == 2_000_000


@pytest.mark.parametrize(
    "failure",
    [
        DatabaseUnavailableError("The database is unavailable."),
        shapes.KGUnavailableError("The knowledge graph is not built or cannot be read."),
        OSError("disk detail"),
    ],
    ids=["database", "kg", "oserror"],
)
def test_build_failure_writes_nothing(env, tmp_path, capsys, monkeypatch, failure):
    """Catches a build failure that leaves a file, a traceback or more than one line."""

    def boom():
        raise failure

    monkeypatch.setattr(shapes, "build_snapshot", boom)
    out = tmp_path / "snap.json"
    code, _, err = run(out, capsys)
    assert code == 1
    assert_one_clean_line(err)
    assert not out.exists()


def test_database_down_through_run_named(env, tmp_path, capsys):
    """Catches a database outage inside run_named that escapes the command."""
    env.returns["run_named"] = DatabaseUnavailableError("The database is unavailable.")
    code, _, err = run(tmp_path / "snap.json", capsys)
    assert code == 1
    assert "The database is unavailable." in err
    assert_one_clean_line(err)


def test_unwritable_out(env, tmp_path, capsys):
    """Fails if an output path under a plain file raises instead of exit 1 with one line."""
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8", newline="\n")
    code, _, err = run(blocker / "snap.json", capsys)
    assert code == 1
    assert_one_clean_line(err)


def test_missing_out_is_usage_error(capsys):
    """Fails if a missing --out is not an argparse exit with code 2."""
    with pytest.raises(SystemExit) as info:
        cli.main(["snapshot"])
    assert info.value.code == 2
