"""Unit tests for the starter jobs."""

from __future__ import annotations

import copy

import ex.templates as t
import pytest
from ex.models import CarKeeperError


def test_ids_are_unique_and_stable() -> None:
    ids = [x.id for x in t.TEMPLATES]
    assert len(ids) == len(set(ids))
    assert ids == [
        "engine_oil",
        "tire_rotation",
        "tire_check",
        "brake_fluid",
        "cabin_filter",
        "engine_air_filter",
        "wipers",
        "battery_12v",
        "coolant",
        "spark_plugs",
        "adblue",
        "timing_belt",
        "transmission_oil",
        "registration",
        "insurance",
        "inspection",
    ]


def test_each_template_has_an_interval() -> None:
    for template in t.TEMPLATES:
        assert template.km or template.months, template.id
        assert template.kind in ("job", "date")
        assert set(template.fuels) <= set(t.FUELS)


def test_for_fuel() -> None:
    electric = [x["id"] for x in t.for_fuel("electric", {})]
    assert "engine_oil" not in electric and "spark_plugs" not in electric
    assert "tire_rotation" in electric and "registration" in electric
    diesel = [x["id"] for x in t.for_fuel("diesel", {})]
    assert "adblue" in diesel and "spark_plugs" not in diesel
    off = t.for_fuel("diesel", {"adblue": {"enabled": False}})
    assert "adblue" not in [x["id"] for x in off]


def test_items_for_converts_and_rounds() -> None:
    rows = t.items_for(
        ["engine_oil", "insurance", "tire_check"],
        unit="mi",
        overrides={"engine_oil": {"km": 16000}},
        names={"engine_oil": "Oil"},
        due_dates={"insurance": "2027-02-01"},
    )
    assert rows == [
        {
            "template_id": "engine_oil",
            "data": {
                "name": "Oil",
                "kind": "job",
                "interval_distance": 9900,
                "interval_months": 12,
            },
        },
        {
            "template_id": "insurance",
            "data": {
                "name": "insurance",
                "kind": "date",
                "interval_distance": None,
                "interval_months": 12,
                "due_date": "2027-02-01",
            },
        },
        {
            "template_id": "tire_check",
            "data": {
                "name": "tire_check",
                "kind": "job",
                "interval_distance": None,
                "interval_months": 1,
            },
        },
    ]
    with pytest.raises(CarKeeperError) as info:
        t.items_for(["nope"], unit="km", overrides={}, names={})
    assert info.value.key == "template_not_found"


@pytest.mark.parametrize("due_dates", [None, {}, {"inspection": ""}])
def test_a_date_job_with_no_date_is_left_out(due_dates) -> None:
    """A date of today made each new car overdue on the next day."""
    ids = ["registration", "wipers", "inspection"]
    dates = None if due_dates is None else {"registration": "2027-03-01", **due_dates}
    rows = t.items_for(ids, unit="km", overrides={}, names={}, due_dates=dates)
    made = [r["template_id"] for r in rows]
    assert made == ids[1:2] if dates is None else ids[:2]
    assert t.left_out(ids, dates) == [i for i in ids if i not in made]


def test_effective_and_clean_overrides() -> None:
    rows = {
        x["id"]: x for x in t.effective({"wipers": {"months": 6, "enabled": False}})
    }
    assert rows["wipers"]["months"] == 6 and rows["wipers"]["enabled"] is False
    assert rows["engine_oil"] == {
        "id": "engine_oil",
        "fuels": list(t.ICE),
        "kind": "job",
        "km": 15000,
        "months": 12,
        "enabled": True,
    }
    assert t.clean_overrides({"wipers": {"months": 6.0, "enabled": 0, "x": 1}}) == {
        "wipers": {"months": 6, "enabled": False}
    }
    for good in (
        {"engine_oil": {"km": None}},
        {"adblue": {"km": None, "months": 12}},
        {"registration": {"months": None}},
    ):
        assert t.clean_overrides(good) == good
    for bad, key in (
        ([], "invalid_field"),
        ({"nope": {}}, "template_not_found"),
        ({"wipers": []}, "template_not_found"),
        ({"wipers": {"months": 0}}, "out_of_range"),
        ({"wipers": {"km": 1_000_001}}, "out_of_range"),
        ({"wipers": {"months": "6"}}, "out_of_range"),
        ({"adblue": {"km": None}}, "interval_required"),
        ({"wipers": {"months": None, "enabled": False}}, "interval_required"),
    ):
        with pytest.raises(CarKeeperError) as info:
            t.clean_overrides(bad)
        assert info.value.key == key, bad


def test_merge_overrides_keeps_what_the_changes_leave_out() -> None:
    stored = {"wipers": {"months": 6, "km": 5000}, "coolant": {"enabled": False}}
    before = copy.deepcopy(stored)
    assert t.merge_overrides(stored, {}) == stored
    assert t.merge_overrides(stored, {"wipers": {"km": None}, "adblue": {}}) == {
        "wipers": {"months": 6, "km": None},
        "coolant": {"enabled": False},
    }
    assert t.merge_overrides(stored, {"wipers": None, "adblue": None}) == {
        "coolant": {"enabled": False}
    }
    assert t.merge_overrides({}, {"adblue": {"months": 3}}) == {"adblue": {"months": 3}}
    assert stored == before


def test_a_change_leaves_a_starter_job_with_an_interval() -> None:
    """The change has only 1 of the 2 intervals, so the stored value counts too."""
    stored = {"engine_oil": {"km": None}, "adblue": {"months": 6}}
    with pytest.raises(CarKeeperError) as info:
        t.merge_overrides(stored, {"engine_oil": {"months": None}})
    assert info.value.key == "interval_required"
    out = t.merge_overrides(stored, {"adblue": {"km": None}})
    assert out["adblue"] == {"months": 6, "km": None}


@pytest.mark.parametrize(
    "bad", [None, [], {"nope": None}, {"wipers": 3}, {"wipers": {"km": 0}}]
)
def test_merge_overrides_refuses_bad_changes(bad) -> None:
    with pytest.raises(CarKeeperError):
        t.merge_overrides({}, bad)
