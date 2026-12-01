"""Source line counting: non-blank, non-comment, non-docstring Python lines."""

import json

import pytest

from docs.report.calc import sloc
from docs.report.calc.files import load_json
from docs.report.calc.tests.conftest import INPUTS

SAMPLE = '''"""Module docstring
over two lines."""

import os  # a trailing comment keeps the line


# a comment-only line
class Box:
    """Class docstring."""

    size = 3

    def area(self):
        """Function docstring."""
        text = """a multi-line
        string value"""
        return self.size * len(text)
'''


def test_count_skips_blanks_comments_and_docstrings():
    assert sloc.count_sloc(SAMPLE) == 7


def test_count_of_an_empty_file_is_zero():
    assert sloc.count_sloc("") == 0


@pytest.mark.parametrize(
    ("path", "counted"),
    [
        ("orchestrator/app.py", True),
        ("rag_engine/contrib/rag_search.py", True),
        ("orchestrator/tests/test_app.py", False),
        ("data_pipeline/clean/tests/helpers.py", False),
        ("database/conftest.py", False),
        ("database/test_x.py", False),
        ("evaluation/core/run.py", False),
        ("orchestrator/notes.md", False),
    ],
)
def test_counted_files_are_product_python_outside_tests(path, counted):
    assert sloc.is_counted(path) is counted


def test_measure_groups_by_package():
    sources = {"orchestrator/a.py": "x = 1\n", "orchestrator/b.py": "y = 2\nz = 3\n"}
    sources["database/q.py"] = "# only a comment\n"
    assert sloc.measure(sources) == {"database": 0, "orchestrator": 3}


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A one-commit git repository in tmp_path, with no global or system git config."""
    (tmp_path / "gitconfig").write_bytes(b"")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "calc test")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "calc-test@example.invalid")
    root = tmp_path / "repo"
    (root / "orchestrator").mkdir(parents=True)
    (root / "orchestrator" / "a.py").write_bytes(b"x = 1\n")
    (root / "notes.py").write_bytes(b"y = 2\n")
    monkeypatch.setattr(sloc, "ROOT", root)
    for args in (("init", "-q"), ("add", "."), ("commit", "-q", "-m", "one")):
        sloc._git(*args)
    (root / "orchestrator" / "a.py").write_bytes(b"x = 1\nchanged = 2\n")
    return root


def test_git_sources_read_files_at_a_commit_not_the_working_tree(repo):
    assert sloc.git_sources("HEAD", ["orchestrator"]) == {"orchestrator/a.py": "x = 1\n"}
    assert len(sloc.short_sha("HEAD")) >= 7


def test_an_unknown_commit_is_one_calc_error(repo):
    with pytest.raises(sloc.CalcError, match="git ls-tree failed"):
        sloc.git_sources("no-such-commit", ["orchestrator"])


def test_main_writes_the_measurement(tmp_path, monkeypatch):
    monkeypatch.setattr(sloc, "git_sources", lambda commit, roots: {"orchestrator/a.py": "x=1\n"})
    monkeypatch.setattr(sloc, "short_sha", lambda commit: "abc1234")
    target = tmp_path / "sloc.json"
    assert sloc.main(["--commit", "abc1234", "--out", str(target)]) == 0
    written = json.loads(target.read_text(encoding="utf-8"))
    assert written["value"] == 1
    assert written["commit"] == "abc1234"
    assert written["packages"] == {"orchestrator": 1}
    assert b"\r" not in target.read_bytes()
    assert written["unit"] == load_json(INPUTS / "sloc.json")["unit"]


def test_main_reports_a_git_failure_in_one_line(tmp_path, monkeypatch, capsys):
    def broken(commit, roots):
        raise sloc.CalcError("git could not read commit nope")

    monkeypatch.setattr(sloc, "git_sources", broken)
    assert sloc.main(["--commit", "nope", "--out", str(tmp_path / "s.json")]) == 1
    assert capsys.readouterr().out.strip().count("\n") == 0


def test_main_reports_an_unwritable_output_without_its_full_path(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sloc, "git_sources", lambda commit, roots: {"orchestrator/a.py": "x=1\n"})
    monkeypatch.setattr(sloc, "short_sha", lambda commit: "abc1234")
    monkeypatch.chdir(tmp_path)
    (tmp_path / "out" / "sloc.json").mkdir(parents=True)
    assert sloc.main(["--out", str(tmp_path / "out" / "sloc.json")]) == 1
    line = capsys.readouterr().out
    assert line == "sloc: cannot write out/sloc.json: it is a folder, not a file\n"
