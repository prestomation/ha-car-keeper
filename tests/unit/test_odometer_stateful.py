"""A model test of the odometer transitions (``readings.py``).

A Hypothesis state machine drives the real transitions and a small model side by
side: typed readings, sensor states (also lower ones and values that are not a
number), admin corrections with an offset, a change of the source and a change of
the unit. After each step it checks the invariants:

* The value only goes down through a correction or a unit change.
* The value is the last stored reading.
* The readings are in time order, with at most 1 sensor reading a day.
* A repair issue comes only from the second lower sensor value in a row.
"""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import ex.readings as r
import ex.units as u
import pytest
from ex.models import CarKeeperError
from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    initialize,
    invariant,
    precondition,
    rule,
)
from stateful import STATEFUL

#: The local offset changes at the end of summer time, a short time after the start.
TZ = ZoneInfo("America/Los_Angeles")
START = dt.datetime(2026, 11, 1, 7, 30, tzinfo=dt.UTC)
VALUES = st.floats(min_value=0, max_value=500_000, allow_nan=False).map(u.round_reading)
#: Values that no odometer has. A load would remove them.
TOO_LARGE = st.sampled_from([10_000_001.0, 123456789.0, 4294967295.0, float("inf")])


class OdometerMachine(RuleBasedStateMachine):
    """The odometer of 1 car."""

    @initialize(value=st.one_of(st.none(), VALUES), unit=st.sampled_from(["km", "mi"]))
    def start(self, value: float | None, unit: str) -> None:
        self.odometer = r.new_odometer(value=value)
        self.unit = unit
        self.readings: list[dict] = []
        self.clock = START
        self.floor = value  # The lowest value the next accepted reading may have.
        self.model_lower: float | None = None

    def _now(self, hours: int) -> str:
        self.clock += dt.timedelta(hours=hours)
        return self.clock.astimezone(TZ).isoformat()

    def _store(self, outcome: r.Outcome) -> None:
        self.odometer = outcome.odometer
        if outcome.reading is not None:
            self.readings = r.add(self.readings, outcome.reading)

    @rule(value=VALUES, hours=st.integers(0, 48))
    def typed(self, value: float, hours: int) -> None:
        current = self.odometer["value"]
        try:
            outcome = r.typed(self.odometer, value, self._now(hours), by="u")
        except CarKeeperError as err:
            assert err.key == "odometer_decreased"
            assert current is not None and value < current
            return
        assert current is None or value >= current
        assert outcome.reading is not None and outcome.reading["value"] == value
        self.model_lower = None
        self._store(outcome)

    @rule(
        raw=st.one_of(
            VALUES,
            st.sampled_from(
                ["unavailable", "unknown", None, "nan", "4294967295", "inf"]
            ),
        ),
        sensor_unit=st.sampled_from(["km", "mi", "m", None, "ft"]),
        hours=st.integers(0, 30),
    )
    def sensor(self, raw: object, sensor_unit: str | None, hours: int) -> None:
        before = self.odometer
        outcome = r.from_entity(before, raw, sensor_unit, self.unit, self._now(hours))
        try:
            number = float(raw)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            number = None
        known = u.known(sensor_unit or self.unit)
        # 4294967295 m is 4294967 km, which an odometer can have.
        is_large = str(raw) in ("4294967295", "inf") and (
            raw == "inf" or sensor_unit != "m"
        )
        readable = number is not None and number == number and known and not is_large
        no_value = r.is_no_value(before, raw, sensor_unit, self.unit)
        assert no_value == (
            number is None or number != number or raw == "inf" or (known and is_large)
        )
        if not readable:
            assert outcome.odometer == before and outcome.reading is None
            assert not outcome.issue
            return
        value = u.round_reading(
            u.convert(number, sensor_unit or self.unit, self.unit) + before["offset"]
        )
        current = before["value"]
        if current is None or value > current:
            assert outcome.reading is not None and outcome.reading["value"] == value
            assert outcome.odometer["lower"] is None and not outcome.issue
            self.model_lower = None
        elif value == current:
            assert outcome.reading is None and not outcome.issue
            self.model_lower = None
        else:
            assert outcome.reading is None
            assert outcome.issue == (self.model_lower is not None)
            assert outcome.odometer["value"] == current
            self.model_lower = value
        self._store(outcome)

    @rule(offset=VALUES, hours=st.integers(0, 48))
    def correct_the_offset(self, offset: float, hours: int) -> None:
        before = self.odometer
        outcome = r.corrected(self.odometer, None, self._now(hours), offset=offset)
        assert outcome.reading is None and not outcome.issue
        assert outcome.odometer == {**before, "offset": offset, "lower": None}
        self.model_lower = None
        self._store(outcome)

    @rule(value=VALUES, offset=st.one_of(st.none(), VALUES), hours=st.integers(0, 48))
    def correct(self, value: float, offset: float | None, hours: int) -> None:
        old_offset = self.odometer["offset"]
        outcome = r.corrected(self.odometer, value, self._now(hours), offset=offset)
        assert outcome.reading is not None and outcome.reading["source"] == "correction"
        assert outcome.odometer["offset"] == (old_offset if offset is None else offset)
        self.model_lower = None
        self.floor = value
        self._store(outcome)

    @rule(value=TOO_LARGE, sign=st.sampled_from([1, -1]))
    def no_odometer_has_this_value(self, value: float, sign: int) -> None:
        now = self._now(0)
        for call in (
            lambda: r.typed(self.odometer, value, now),
            lambda: r.corrected(self.odometer, value, now),
            lambda: r.corrected(self.odometer, None, now, offset=sign * value),
            lambda: r.corrected(self.odometer, 5, now, offset=sign * value),
        ):
            with pytest.raises(CarKeeperError) as info:
                call()
            assert info.value.key in ("invalid_reading", "out_of_range")

    @invariant()
    def a_load_keeps_the_odometer(self) -> None:
        if self.readings:
            assert 0 <= self.odometer["value"] <= 10_000_000

    @rule(source=st.sampled_from(["manual", "entity"]))
    def bind(self, source: str) -> None:
        entity = "sensor.odo" if source == "entity" else None
        out = r.bound(self.odometer, source, entity)
        assert out["value"] == self.odometer["value"]
        assert out["entity_id"] == entity
        if source == "manual" or self.odometer["source"] == "manual":
            self.model_lower = None
        self.odometer = out

    @precondition(lambda self: self.readings)
    @rule(unit=st.sampled_from(["km", "mi"]))
    def change_unit(self, unit: str) -> None:
        if unit == self.unit:
            return
        self.odometer = r.convert_odometer(self.odometer, self.unit, unit)
        self.readings = r.convert_readings(self.readings, self.unit, unit)
        if self.odometer.get("lower") is not None:
            self.model_lower = self.odometer["lower"]
        self.unit = unit
        self.floor = self.odometer["value"]

    @invariant()
    def value_is_the_last_reading(self) -> None:
        if self.readings:
            assert self.odometer["value"] == self.readings[-1]["value"]

    @invariant()
    def readings_are_in_order_with_one_sensor_reading_a_day(self) -> None:
        stamps = [dt.datetime.fromisoformat(row["ts"]) for row in self.readings]
        assert stamps == sorted(stamps)
        days = [row["ts"][:10] for row in self.readings if row["source"] == "entity"]
        assert len(days) == len(set(days))

    @invariant()
    def value_goes_down_only_by_a_correction(self) -> None:
        last_correction = max(
            (i for i, row in enumerate(self.readings) if row["source"] == "correction"),
            default=-1,
        )
        after = [row["value"] for row in self.readings[last_correction + 1 :]]
        # A sensor reading can replace an earlier one of the same day, so compare the
        # value with the readings after the last correction.
        assert after == sorted(after)


TestOdometer = OdometerMachine.TestCase
TestOdometer.settings = STATEFUL


def test_typed_refuses_a_negative_value() -> None:
    with pytest.raises(CarKeeperError) as info:
        r.typed(r.new_odometer(), -1, "2026-01-01T00:00:00+00:00")
    assert info.value.key == "invalid_reading"
    with pytest.raises(CarKeeperError) as info:
        r.corrected(r.new_odometer(), -1, "2026-01-01T00:00:00+00:00")
    assert info.value.key == "invalid_reading"
    with pytest.raises(CarKeeperError) as info:
        r.corrected(r.new_odometer(), None, "2026-01-01T00:00:00+00:00")
    assert info.value.key == "correction_empty"


def test_bound_checks_the_source() -> None:
    with pytest.raises(CarKeeperError) as info:
        r.bound(r.new_odometer(), "cloud", None)
    assert info.value.placeholders == {"field": "source"}
    with pytest.raises(CarKeeperError) as info:
        r.bound(r.new_odometer(), "entity", None)
    assert info.value.key == "field_required"


def test_new_odometer_and_reading_shapes() -> None:
    assert r.new_odometer("entity", "sensor.x", 12.34) == {
        "source": "entity",
        "entity_id": "sensor.x",
        "value": 12.3,
        "updated": None,
        "offset": 0.0,
        "lower": None,
    }
    assert r.new_odometer("manual", "sensor.x")["entity_id"] is None
    assert r.reading(5.55, "t", "manual", "u") == {
        "ts": "t",
        "value": 5.6,
        "source": "manual",
        "by": "u",
    }


def test_a_sensor_value_with_an_offset_and_a_unit() -> None:
    odometer = {**r.new_odometer(value=10.0), "offset": 50.0}
    out = r.from_entity(odometer, "1609.344", "m", "mi", "2026-01-02T00:00:00+00:00")
    assert out.reading is not None and out.reading["value"] == 51.0
    same = r.from_entity(out.odometer, 1609.344, "m", "mi", "2026-01-03T00:00:00+00:00")
    assert same.reading is None and same.odometer["value"] == 51.0


def test_the_largest_reading() -> None:
    now = "2026-01-02T00:00:00+00:00"
    top = r.MAX_READING
    odometer = r.new_odometer()
    for out in (
        r.typed(odometer, top, now),
        r.corrected(odometer, top, now, offset=-top),
        r.from_entity(odometer, top, "km", "km", now),
    ):
        assert out.reading is not None and out.reading["value"] == top
        # The same distance in km is more than a load accepts.
        assert r.convert_odometer(out.odometer, "mi", "km")["value"] == top
        assert r.convert_readings([out.reading], "mi", "km")[0]["value"] == top
    with pytest.raises(CarKeeperError):
        r.typed(odometer, float("nan"), now)
    # The offset counts too, and a first value below 0 is no reading.
    high = {**odometer, "offset": 1.0}
    assert r.from_entity(high, top, "km", "km", now).odometer == high
    assert r.is_no_value(high, top, "km", "km")
    low = {**odometer, "offset": -50.0}
    assert r.from_entity(low, 20, "km", "km", now) == r.Outcome(low)
    assert not r.is_no_value(low, 20, "km", "km")
    assert not r.is_no_value(low, -5, "km", "km")


def test_the_time_of_a_reading_has_a_time_zone() -> None:
    assert r.moment("2026-01-01") == dt.datetime(2026, 1, 1, tzinfo=dt.UTC).timestamp()
    # 08:00 in the zone +02:00 is before 07:00 in UTC.
    assert r.moment("2026-01-01T08:00:00+02:00") < r.moment("2026-01-01T07:00:00+00:00")


def test_merge_keeps_the_known_readings() -> None:
    def row(hour: int, value: float, source: str = "entity", day: int = 1) -> dict:
        ts = f"2026-01-{day:02d}T{hour:02d}:00:00+00:00"
        return {"ts": ts, "value": value, "source": source, "by": None}

    rows = [row(8, 100.0), row(9, 120.0, "manual")]
    # The same reading, also with the rounding of a conversion.
    assert r.merge(rows, row(9, 120.2, "manual")) is rows
    assert r.merge(rows, row(9, 121.0, "manual")) == [*rows, row(9, 121.0, "manual")]
    # Of 2 sensor readings of a day, the later one stays.
    assert r.merge(rows, row(7, 90.0)) is rows
    assert r.merge(rows, row(10, 130.0)) == [rows[1], row(10, 130.0)]
    assert r.merge(rows, row(7, 90.0, day=2))[-1] == row(7, 90.0, day=2)
    assert r.merge(rows, row(7, 90.0, "manual"))[0] == row(7, 90.0, "manual")


@pytest.mark.parametrize(
    ("old", "new", "want"),
    [
        ((418000, "2026-10-05"), (41800, "2026-10-05"), True),
        ((418000, "2026-10-05"), (41000, "2026-10-01"), True),
        ((41000, "2026-10-05"), (41000, "2026-10-01"), True),
        ((418000, "2026-10-05"), (None, None), True),
        ((418000, "2026-10-05"), (41000, "2026-10-06"), False),
        ((41000, "2026-10-05"), (41000, "2026-10-05"), False),
        ((41000, "2026-10-05"), (41800, "2026-10-05"), False),
        ((41000, None), (40000, "2026-10-05"), False),
        ((None, None), (40000, "2026-10-05"), False),
    ],
)
def test_an_odometer_went_back(old, new, want) -> None:
    """A correction by an admin is a newer reading, so its lower value is no return."""
    pairs = [dict(zip(("value", "updated"), side, strict=True)) for side in (old, new)]
    assert r.went_back(*pairs) is want
