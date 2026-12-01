"""PERT: expected times, variances, forward and backward pass, critical path, probability."""

from datetime import date, datetime

import pytest

from docs.report.calc import pert
from docs.report.calc.files import CalcError, load_json, num
from docs.report.calc.tests.conftest import INPUTS


def _act(act_id, o, m, p, preds=()):
    return {"id": act_id, "name": act_id, "wbs": "1", "preds": list(preds), "o": o, "m": m, "p": p}


NETWORK = [
    _act("A", 2, 2, 2),
    _act("B", 1, 3, 5, ["A"]),
    _act("C", 0, 1, 8, ["A"]),
    _act("D", 2, 2, 2, ["B", "C"]),
]


def test_expected_time_weights_most_likely_four_times():
    assert pert.expected(1, 2, 9) == pytest.approx(3.0)


def test_variance_squares_a_sixth_of_the_range():
    assert pert.variance(1, 13) == pytest.approx(4.0)


def test_forward_and_backward_pass():
    rows = {r["id"]: r for r in pert.schedule(NETWORK)}
    assert (rows["A"]["es"], rows["A"]["ef"]) == (0, 2)
    assert (rows["B"]["es"], rows["B"]["ef"]) == (2, 5)
    assert rows["C"]["te"] == pytest.approx(2.0)
    assert (rows["C"]["ls"], rows["C"]["lf"]) == (pytest.approx(3.0), pytest.approx(5.0))
    assert rows["C"]["slack"] == pytest.approx(1.0)
    assert (rows["D"]["es"], rows["D"]["lf"]) == (5, 7)
    assert rows["B"]["slack"] == pytest.approx(0.0)


def test_schedule_does_not_change_its_input():
    acts = [dict(a) for a in NETWORK]
    pert.schedule(acts)
    assert acts == NETWORK


def test_critical_path_and_its_variance_skip_non_critical_activities():
    rows = pert.schedule(NETWORK)
    assert pert.critical_paths(rows) == [["A", "B", "D"]]
    assert pert.path_variance(["A", "B", "D"], rows) == pytest.approx((4 / 6) ** 2)


def test_ties_give_every_critical_path():
    acts = [_act("A", 1, 1, 1), _act("B", 2, 2, 2, ["A"]), _act("C", 1, 2, 3, ["A"])]
    rows = pert.schedule(acts)
    assert pert.critical_paths(rows) == [["A", "B"], ["A", "C"]]
    assert pert.chosen_path(rows) == ["A", "C"]


@pytest.mark.parametrize(
    ("days", "last_p"),
    [(294285.71, 68.77), (141291.67, 41.85235227101554), (388483.04, 38.852977969197276)],
    ids=["two-decimals", "slack-rounds-up-one-step", "slack-rounds-down-one-step"],
)
def test_a_zero_slack_rounded_one_step_off_is_still_critical(days, last_p):
    rows = pert.schedule([_act("A", days, days, days), _act("B", 0.1, 0.1, last_p, ["A"])])
    assert pert.chosen_path(rows) == ["A", "B"]
    for row in rows:
        for key in ("es", "ef", "ls", "lf", "slack"):
            assert not num(row[key], 3).startswith("-"), (row["id"], key)


@pytest.mark.parametrize(
    "acts",
    [
        [_act("A", 1, 1, 1, ["B"]), _act("B", 1, 1, 1, ["A"])],
        [_act("A", 1, 1, 1, ["Z"])],
        [_act("A", 3, 2, 4)],
        [_act("A", 1, 1, 1), _act("A", 1, 1, 1)],
        [_act("A", -1, 1, 1)],
    ],
    ids=["cycle", "unknown-pred", "o-above-m", "duplicate", "negative"],
)
def test_schedule_refuses_a_bad_network(acts):
    with pytest.raises(CalcError):
        pert.schedule(acts)


def test_probability_uses_the_normal_distribution():
    z, prob = pert.finish_probability(7, 6, 1)
    assert z == pytest.approx(1.0)
    assert prob == pytest.approx(0.841345, abs=1e-6)


def test_probability_without_variance_is_certain_either_way():
    assert pert.finish_probability(7, 6, 0) == (None, 1.0)
    assert pert.finish_probability(5, 6, 0) == (None, 0.0)


def test_working_days_skip_the_non_working_day():
    days = pert.working_days(date(2026, 11, 24), date(2026, 12, 6), {date(2026, 11, 27)})
    assert len(days) == 12
    assert date(2026, 11, 27) not in days
    assert pert.to_datetime(3, days) == datetime(2026, 11, 28)
    assert pert.to_datetime(3.5, days) == datetime(2026, 11, 28, 12)
    assert pert.to_datetime(12, days) == datetime(2026, 12, 7)


def test_a_finish_ends_on_its_own_working_day():
    days = pert.working_days(date(2026, 11, 24), date(2026, 12, 6), {date(2026, 11, 27)})
    assert pert.to_datetime(3, days, end=True) == datetime(2026, 11, 27)
    assert pert.to_datetime(3.5, days, end=True) == datetime(2026, 11, 28, 12)
    assert pert.to_datetime(12, days, end=True) == datetime(2026, 12, 7)


def test_day_of_a_start_and_a_finish():
    days = pert.working_days(date(2026, 11, 24), date(2026, 11, 30), set())
    assert pert.start_day(1, days) == date(2026, 11, 25)
    assert pert.finish_day(3, days) == date(2026, 11, 26)
    assert pert.finish_day(2.5, days) == date(2026, 11, 26)


def test_the_real_network_reproduces_the_git_history():
    data = load_json(INPUTS / "schedule.json")
    result = pert.analyse(data)
    days = result["days"]
    for row in result["rows"]:
        if "actual" not in row:
            continue
        start, finish = (date.fromisoformat(d) for d in row["actual"])
        if row["te"] == 0:
            assert pert.finish_day(row["ef"], days) == finish
            continue
        assert pert.start_day(row["es"], days) == start, row["id"]
        assert pert.finish_day(row["ef"], days) == finish, row["id"]


def test_the_real_network_is_scored_against_the_deadline():
    result = pert.analyse(load_json(INPUTS / "schedule.json"))
    assert result["deadline"] == 12
    assert 0 < result["probability"] < 1
    assert result["length"] == pytest.approx(result["rows_by_id"]["U"]["ef"])
    text = pert.render(result)
    assert "te = (o + 4m + p) / 6" in text
    assert "Critical path" in text
    assert all(r[k] >= 0 for r in result["rows"] for k in ("es", "ls", "slack"))
    assert "-0.00" not in text
    assert "the probability is conservative" in text


def test_a_plan_that_ends_after_the_deadline_is_scheduled():
    data = load_json(INPUTS / "schedule.json")
    late = next(a for a in data["activities"] if a["id"] == "S")
    late.update(o=3, m=3, p=3)
    result = pert.analyse(data)
    assert result["length"] > result["deadline"]
    assert result["probability"] < 0.5
    text = pert.render(result)
    rows = {line.split(" | ")[0]: line for line in text.splitlines() if line.startswith("| ")}
    assert rows["| U"].endswith("| after deadline | after deadline | planned |")
    assert rows["| S"].endswith("| 2026-12-04 | after deadline | planned |")


def test_a_day_past_the_calendar_is_none():
    days = pert.working_days(date(2026, 11, 24), date(2026, 11, 30), set())
    assert pert.start_day(7, days) is None
    assert pert.start_day(6.5, days) == date(2026, 11, 30)
    assert pert.finish_day(7, days) == date(2026, 11, 30)
    assert pert.finish_day(7.5, days) is None


def _bad_schedules():
    data = load_json(INPUTS / "schedule.json")
    wbs = data["wbs"]
    return {
        "no-root-wbs": {"wbs": wbs[1:]},
        "two-root-wbs": {"wbs": [*wbs, {"code": "2", "name": "Other"}]},
        "wbs-code-not-numbers": {"wbs": [*wbs, {"code": "1.a", "name": "Other"}]},
        "activity-wbs-number": {"activities": [{**data["activities"][0], "wbs": 7}]},
        "activity-wbs-not-numbers": {"activities": [{**data["activities"][0], "wbs": "1.x.1"}]},
        "activity-wbs-parent-unknown": {"activities": [{**data["activities"][0], "wbs": "1.9.1"}]},
        "activity-name-number": {"activities": [{**data["activities"][0], "name": 5}]},
        "activity-id-empty": {"activities": [{**data["activities"][0], "id": ""}]},
        "duration-text": {"activities": [{**data["activities"][0], "o": "1"}]},
        "no-activities": {"activities": []},
        "day-off-not-a-date": {"non_working_days": [{"date": "27 Nov"}]},
        "deadline-before-start": {"deadline": {"value": "2026-11-01"}},
        "note-number": {"status_note": 5},
        "ends-past-the-calendar": {"activities": [{**data["activities"][0], "p": 1e9}]},
        "duration-too-large": {"activities": [{**data["activities"][0], "p": 1e300}]},
        "deadline-last-date": {"deadline": {"value": "9999-12-31"}},
        "status-last-date": {"status_date": {"value": "9999-12-31"}},
        "day-off-last-date": {"non_working_days": [{"date": "9999-12-31"}]},
    }


@pytest.mark.parametrize("name", list(_bad_schedules()))
def test_analyse_refuses_a_bad_schedule_in_one_line(name):
    data = {**load_json(INPUTS / "schedule.json"), **_bad_schedules()[name]}
    with pytest.raises(CalcError, match="schedule.json"):
        pert.analyse(data)
