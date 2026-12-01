"""The build command: every output, determinism and one friendly line per failure."""

import json
import shutil
from pathlib import Path

import matplotlib.pyplot as plt
import pytest

from docs.report.calc import build, charts
from docs.report.calc.files import CalcError
from docs.report.calc.tests.conftest import INPUTS

OUTPUTS = [
    "fpa.md",
    "cocomo.md",
    "schedule.md",
    "value.md",
    "matrix.md",
    "decision_tables.md",
    "summary.md",
    "summary.json",
    "gantt.png",
    "pert.png",
    "wbs.png",
]


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("out")
    assert build.main(["--out", str(out)]) == 0
    return out


def test_build_writes_every_output(built):
    for name in OUTPUTS:
        assert (built / name).stat().st_size > 0, name


def test_text_outputs_use_lf_line_endings(built):
    for name in OUTPUTS:
        if not name.endswith(".png"):
            assert b"\r" not in (built / name).read_bytes(), name


def test_build_is_deterministic(built, tmp_path):
    assert build.main(["--out", str(tmp_path)]) == 0
    for name in OUTPUTS:
        assert (tmp_path / name).read_bytes() == (built / name).read_bytes(), name


def test_summary_holds_the_headline_numbers(built):
    summary = json.loads((built / "summary.json").read_text(encoding="utf-8"))
    for key in ["ufp", "vaf", "afp", "kloc", "effort", "tdev", "critical_path", "probability"]:
        assert key in summary, key
    for key in ["npv", "roi", "payback_years", "matrix_winner", "break_even_cases"]:
        assert key in summary, key
    assert summary["npv_benefit_stress"] < summary["npv"]
    assert summary["npv_other_basis"] < summary["npv"]
    assert summary["vaf"] == pytest.approx(0.65 + 0.01 * summary["tdi"])
    assert summary["matrix_winner"] == "hybrid"


def test_success_prints_one_line(tmp_path, capsys):
    assert build.main(["--out", str(tmp_path)]) == 0
    assert capsys.readouterr().out.count("\n") == 1


def _copy_inputs(tmp_path):
    target = tmp_path / "inputs"
    shutil.copytree(INPUTS, target)
    return target


def _fails_with(argv, capsys, *words):
    assert build.main(argv) == 1
    captured = capsys.readouterr()
    line = captured.out
    assert line.count("\n") == 1 and not captured.err
    for word in words:
        assert word in line
    assert "Traceback" not in line


def test_missing_input_file(tmp_path, capsys):
    inputs = _copy_inputs(tmp_path)
    (inputs / "value.json").unlink()
    argv = ["--inputs", str(inputs), "--out", str(tmp_path / "out")]
    _fails_with(argv, capsys, "not found", "value.json")


def test_invalid_json(tmp_path, capsys):
    inputs = _copy_inputs(tmp_path)
    (inputs / "matrix.json").write_text("{not json", encoding="utf-8")
    argv = ["--inputs", str(inputs), "--out", str(tmp_path / "out")]
    _fails_with(argv, capsys, "invalid JSON", "matrix.json")


def test_input_that_is_not_utf8(tmp_path, capsys):
    inputs = _copy_inputs(tmp_path)
    (inputs / "fpa.json").write_bytes(b'{"a": "\xff"}')
    argv = ["--inputs", str(inputs), "--out", str(tmp_path / "out")]
    _fails_with(argv, capsys, "UTF-8", "fpa.json")


def test_invalid_field_value(tmp_path, capsys):
    inputs = _copy_inputs(tmp_path)
    data = json.loads((inputs / "matrix.json").read_text(encoding="utf-8"))
    data["criteria"][0]["weight"] = 0.9
    (inputs / "matrix.json").write_text(json.dumps(data), encoding="utf-8")
    argv = ["--inputs", str(inputs), "--out", str(tmp_path / "out")]
    _fails_with(argv, capsys, "weights")


def test_missing_field(tmp_path, capsys):
    inputs = _copy_inputs(tmp_path)
    data = json.loads((inputs / "value.json").read_text(encoding="utf-8"))
    del data["discount_rate"]
    (inputs / "value.json").write_text(json.dumps(data), encoding="utf-8")
    argv = ["--inputs", str(inputs), "--out", str(tmp_path / "out")]
    _fails_with(argv, capsys, "discount_rate")


def test_output_path_that_is_a_folder(tmp_path, capsys):
    out = tmp_path / "out"
    (out / "fpa.md").mkdir(parents=True)
    _fails_with(["--out", str(out)], capsys, "fpa.md", "folder")


def test_unwritable_output_folder(tmp_path, capsys, monkeypatch):
    def refuse(self, *args, **kwargs):
        raise PermissionError(13, "Permission denied", str(self))

    monkeypatch.setattr(Path, "write_text", refuse)
    _fails_with(["--out", str(tmp_path / "out")], capsys, "permission")


def test_output_folder_under_a_file(tmp_path, capsys):
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    _fails_with(["--out", str(blocker / "out")], capsys, "cannot")


def test_zero_size_is_one_line(tmp_path, capsys):
    inputs = _copy_inputs(tmp_path)
    data = json.loads((inputs / "sloc.json").read_text(encoding="utf-8"))
    data["value"] = 0
    (inputs / "sloc.json").write_text(json.dumps(data), encoding="utf-8")
    argv = ["--inputs", str(inputs), "--out", str(tmp_path / "out")]
    _fails_with(argv, capsys, "sloc.json", "value")


def test_the_day_before_the_last_calendar_date_is_still_drawn(tmp_path):
    inputs = _copy_inputs(tmp_path)
    data = json.loads((inputs / "schedule.json").read_text(encoding="utf-8"))
    data["deadline"]["value"] = "9999-12-30"
    (inputs / "schedule.json").write_text(json.dumps(data), encoding="utf-8")
    assert build.main(["--inputs", str(inputs), "--out", str(tmp_path / "out")]) == 0
    assert (tmp_path / "out" / "gantt.png").stat().st_size > 0


DELETE = object()


def _places(node, here=()):
    """Every field, and the first and last item of every list, as a path."""
    if isinstance(node, dict):
        items = list(node.items())
    elif isinstance(node, list):
        items = [(i, node[i]) for i in sorted({0, len(node) - 1})] if node else []
    else:
        items = []
    for key, child in items:
        yield (*here, key), child
        yield from _places(child, (*here, key))


def _changes(key, value):
    out = [None, []]
    if isinstance(key, str):
        out.append(DELETE)
    if isinstance(value, int | float) and not isinstance(value, bool):
        out += [-1, 0, float("inf"), 10**400, 1e9, 1e300, 1e308, 1e-300]
    if isinstance(value, str):
        out += ["", "1.a", "9999-12-31"]
    return out


def _changed(data, name, path, value):
    copy = json.loads(json.dumps(data))
    target = copy[name]
    for key in path[:-1]:
        target = target[key]
    if value is DELETE:
        del target[path[-1]]
    else:
        target[path[-1]] = value
    return copy


def _draw_without_saving(fig, path):
    plt.close(fig)


@pytest.mark.parametrize("name", build.INPUT_NAMES)
def test_every_single_bad_field_is_refused_as_data(name, monkeypatch):
    """One changed field either still builds or fails with CalcError, never a Python error.

    A schedule change that builds also draws the Gantt chart, the chart that draws dates.
    """
    monkeypatch.setattr(charts, "_save", _draw_without_saving)
    data = build._load(INPUTS)
    for path, value in _places(data[name]):
        for change in _changes(path[-1], value):
            changed = _changed(data, name, path, change)
            try:
                results = build.compute(changed)
                build.documents(results, changed)
                if name == "schedule.json":
                    charts.gantt(results["schedule"], None)
            except CalcError:
                continue
            except Exception as err:
                pytest.fail(f"{name} {path} = {change!r}: {type(err).__name__}: {err}")
