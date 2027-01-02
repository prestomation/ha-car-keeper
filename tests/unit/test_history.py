"""Unit tests for the service history: the reading that a job counts from."""

from __future__ import annotations

import ex.history as h
import ex.models as m
import ex.readings as r
import pytest

READINGS = [
    {"ts": "2026-03-01T08:00:00+01:00", "value": 11000.0, "source": "manual"},
    {"ts": "2026-05-01T08:00:00+01:00", "value": 13000.0, "source": "entity"},
]


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        ("2026-02-28", None),  # A later reading is too high.
        ("2026-03-01", 11000.0),
        ("2026-04-30", 11000.0),
        ("2026-05-01", 13000.0),
        ("2026-09-01", 13000.0),
    ],
)
def test_reading_at_takes_the_last_one_on_or_before_the_date(day, expected) -> None:
    assert h.reading_at(day, READINGS) == expected
    assert h.reading_at(day, reversed(READINGS)) == expected


def test_reading_at_reads_the_services_and_the_start() -> None:
    assert h.reading_at("2026-04-01", []) is None
    services = [
        {"date": "2026-04-01", "reading": 12000},
        {"date": "2026-04-15", "reading": None},
        {"date": None, "reading": 1.0},
    ]
    start = {"date": "2026-01-01", "reading": 9000.0}
    assert h.reading_at("2026-04-20", READINGS, services, start) == 12000.0
    assert h.reading_at("2026-02-01", READINGS, services, start) == 9000.0
    assert h.reading_at("2026-02-01", [], [], {"date": "2026-01-01"}) is None
    # The reading of a sensor on the same day is later than a start with no time.
    same_day = {"date": "2026-05-01", "reading": 12500.0}
    assert h.reading_at("2026-05-01", READINGS, [], same_day) == 13000.0


def test_reading_at_drops_the_readings_that_a_correction_made_wrong() -> None:
    down = {"ts": "2026-06-01T08:00:00+01:00", "value": 11000.0, "source": "correction"}
    rows = [*READINGS, down]
    # 13000 was wrong. 11000 is not higher than the correction, so it stays.
    assert h.reading_at("2026-05-15", rows) == 11000.0
    assert h.reading_at("2026-06-01", rows) == 11000.0
    only_wrong = [READINGS[1], {**down, "value": 500.0}]
    assert h.reading_at("2026-05-15", only_wrong) is None


def _service(**kw):
    return {
        "id": "s",
        "car_id": "c",
        "date": "2026-04-01",
        "reading": None,
        "logged": "2026-04-01T09:00:00+02:00",
        "items": ["i"],
        **kw,
    }


def test_refresh_gives_a_last_service_with_no_reading_the_best_one() -> None:
    item = {"id": "i", "car_id": "c", "start": {"date": "2026-01-01", "reading": 9000}}
    services = {"s": _service()}

    def reading(items=None, rows=services, **kw):
        changed = h.refresh(items or {"i": item}, rows, ["gone", "i"], **kw)
        return changed["i"]["last_done"]["reading"]

    assert reading(readings={"c": READINGS, "d": []}) == 11000.0
    assert reading(readings={"d": READINGS}) == reading() == 9000.0
    assert reading({"i": {"id": "i", "car_id": "c"}}) is None
    assert reading(rows={"s": _service(reading=10.0)}, readings={"c": READINGS}) == 10
    # A service of another car says nothing about this car.
    other = _service(id="o", car_id="d", items=[], reading=5.0, date="2026-03-30")
    near = {**other, "car_id": "c"}
    assert reading(rows={"s": _service(), "o": other}) == 9000.0
    assert reading(rows={"s": _service(), "o": near}) == 5.0


def test_mark_edited_keeps_the_first_cost() -> None:
    done = {"ts": "x"}
    h.mark_edited(done, {"cost": 5.0}, {"cost": 5.0})
    assert done == {"ts": "x", "edit": True}
    h.mark_edited(done, {"cost": None}, {"cost": 5.0})
    assert done == {"ts": "x", "edit": True}
    h.mark_edited(done, {"cost": 5.0}, {"cost": None})
    h.mark_edited(done, {"cost": 7.0}, {"cost": 9.0})
    assert done == {"ts": "x", "edit": True, "old_cost": 5.0}


def test_completion_view_is_a_copy() -> None:
    service = _service(notes="N", who=None, cost=3, shop="Ann's")
    view = h.completion_view(service)
    assert view == {
        "date": "2026-04-01",
        "reading": None,
        "items": ["i"],
        "notes": "N",
        "who": None,
        "cost": 3,
    }
    assert view["items"] is not service["items"]


@pytest.mark.parametrize(
    ("car", "data", "expected"),
    [
        ({"value": 500.0}, {}, 500.0),
        ({"value": 500.0}, {"date": "2026-10-15"}, 500.0),
        ({"value": 500.0}, {"date": "2026-10-14"}, None),
        ({"value": 500.0}, {"reading": 450}, 450),
        ({"value": None}, {}, None),
        (None, {}, None),
    ],
)
def test_a_service_of_today_takes_the_odometer(car, data, expected) -> None:
    service = m.build_service(
        {"items": ["i"], **data},
        service_id="s",
        car={"id": "c", "unit": "km", "odometer": car},
        items={"i": {"id": "i", "car_id": "c"}},
        today="2026-10-15",
        now="2026-10-15T08:00:00+02:00",
    )
    assert service["reading"] == expected
    assert service["parts_used"] == []


def test_a_new_service_keeps_its_parts() -> None:
    part = {"asset_id": "a", "part_id": "p", "quantity": 2}
    service = m.build_service(
        {"items": ["i"], "parts_used": [part]},
        service_id="s",
        car={"id": "c", "unit": "km", "odometer": None},
        items={"i": {"id": "i", "car_id": "c"}},
        today="2026-10-15",
        now="2026-10-15T08:00:00+02:00",
    )
    assert service["parts_used"] == [part]


CAR = {"id": "c", "unit": "km", "odometer": {"value": 50000.0}}
ITEMS = {"i": {"id": "i", "car_id": "c"}}


def _filled():
    return m.build_service(
        {"items": ["i"]},
        service_id="s",
        car=CAR,
        items=ITEMS,
        today="2026-10-15",
        now="2026-10-15T08:00:00+02:00",
    )


def test_a_reading_that_the_user_did_not_type_goes_with_the_date() -> None:
    service = _filled()
    assert service["reading_filled"] is True

    def update(row, data):
        return m.update_service(row, data, CAR, ITEMS, "2026-10-16")

    moved, changed = update(service, {"date": "2026-06-01"})
    assert moved["reading"] is None and "reading_filled" not in moved
    assert changed == ["date", "reading"]
    # A form can send the old reading with the new date. Nobody typed it.
    same = {"date": "2026-06-01", "reading": 50000.0}
    assert update(service, same)[0]["reading"] is None
    other, changed = update(service, {"cost": 5})
    assert other["reading"] == 50000.0 and changed == ["cost"]
    assert other["reading_filled"] is True
    typed, _ = update(service, {"reading": 49000, "date": "2026-06-01"})
    assert typed["reading"] == 49000 and "reading_filled" not in typed
    assert update(typed, {"date": "2026-05-01"})[0]["reading"] == 49000


def test_a_sensor_is_gone_after_3_days_with_no_number() -> None:
    odometer = {"value": 10.0, "offset": 0, "updated": "2026-01-01T08:00:00+00:00"}
    first = r.silent(odometer, "2026-10-10T08:00:00+00:00")
    assert first == {**odometer, "gone_since": "2026-10-10T08:00:00+00:00"}
    again = r.silent(first, "2026-10-11T08:00:00+00:00")
    assert again == first
    assert not r.is_gone(odometer, "2026-10-13T08:00:00+00:00")
    assert not r.is_gone(first, "2026-10-13T07:59:59+00:00")
    assert r.is_gone(first, "2026-10-13T08:00:00+00:00")
    for raw in (10, 11, 9):
        back = r.from_entity(first, raw, "km", "km", "2026-10-13T09:00:00+00:00")
        assert "gone_since" not in back.odometer
    kept = r.from_entity(first, "unknown", "km", "km", "2026-10-13T09:00:00+00:00")
    assert kept.odometer == first
    assert "gone_since" not in r.bound(first, "entity", "sensor.other")


def test_readings_at_the_end_of_summer_time_are_in_order() -> None:
    summer = r.reading(50000, "2026-11-01T01:50:00-07:00", "manual", None)
    winter = r.reading(50010, "2026-11-01T01:10:00-08:00", "manual", None)
    assert r.add(r.add([], winter), summer) == [summer, winter]
    assert h.reading_at("2026-11-01", [winter, summer]) == 50010
    first, last = (
        {"id": i, "date": "2026-11-01", "items": ["j"], "logged": row["ts"]}
        for i, row in (("a", summer), ("b", winter))
    )
    assert h.last_done("j", [last, first])["service_id"] == "b"


@pytest.mark.parametrize("bad", [None, "", "noon"])
def test_a_time_that_is_no_time_comes_first(bad) -> None:
    assert r.moment(bad) < r.moment("1971-01-01")
    assert r.moment("2026-11-01T01:00:00") == r.moment("2026-11-01T01:00:00+00:00")


def test_the_same_source_changes_nothing() -> None:
    """The form of a car sends its source each time."""
    odometer = {
        **r.new_odometer(value=30000.0),
        "source": "entity",
        "entity_id": "sensor.a",
        "lower": 90.0,
        "gone_since": "2026-10-10T08:00:00+00:00",
    }
    assert r.bound(odometer, "entity", "sensor.a") == odometer
    other = r.bound(odometer, "entity", "sensor.b")
    assert other["lower"] is None and "gone_since" not in other
    typed = r.bound(odometer, "manual", "sensor.a")
    assert typed["entity_id"] is None and typed["lower"] is None


def test_the_last_reading_of_the_hour_that_comes_2_times_counts() -> None:
    rows = [
        r.reading(2000, "2026-11-01T01:10:00-08:00", "manual", None),
        r.reading(1000, "2026-11-01T01:50:00-07:00", "manual", None),
    ]
    assert h.reading_at("2026-11-01", rows) == 2000
