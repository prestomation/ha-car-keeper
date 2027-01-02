"""The odometer of a car: the pure transitions and the list of readings.

The odometer of a car is the dict ``car["odometer"]``:

* ``source``: ``manual`` (a person types it) or ``entity`` (a sensor feeds it).
* ``entity_id``: the sensor of an ``entity`` odometer.
* ``value``: the last reading in the unit of the car, or None.
* ``updated``: the time of that reading.
* ``offset``: added to each later sensor value, after a new instrument cluster.
* ``lower``: the first lower sensor value since the last accepted one, or None.

Each transition takes the odometer and returns the next odometer and the reading
to store, or no reading. A transition never changes its input.

* :func:`typed` refuses a value below the last one with ``odometer_decreased``.
* :func:`from_entity` ignores a value that is not a number, and 1 lower value. A
  second lower value asks an admin to look (``Outcome.issue``).
* :func:`corrected` sets any value, also a lower one, and can set the offset.

:func:`is_gone` says when a sensor that reports no number needs the user.

The readings of a car are a list in time order. A sensor keeps at most 1 reading a
day: a new sensor reading replaces a sensor reading of the same day. The reading of a
service follows its service: an edit or a delete of the service changes it
(:func:`follow_service`).

This module is pure. It imports no Home Assistant code. The caller passes ``now``.
"""

from __future__ import annotations

import copy
import datetime as dt
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from . import units
from .history import moment
from .models import FILLED, MAX_READING, CarKeeperError, number

MANUAL = "manual"
ENTITY = "entity"
SERVICE = "service"
CORRECTION = "correction"
SOURCES = (MANUAL, ENTITY)
READING_SOURCES = (MANUAL, ENTITY, SERVICE, CORRECTION)


def new_odometer(
    source: str = MANUAL, entity_id: str | None = None, value: float | None = None
) -> dict[str, Any]:
    """The odometer of a new car."""
    return {
        "source": source,
        "entity_id": entity_id if source == ENTITY else None,
        "value": None if value is None else units.round_reading(value),
        "updated": None,
        "offset": 0.0,
        "lower": None,
    }


def reading(value: float, ts: str, source: str, by: str | None) -> dict[str, Any]:
    """1 stored reading."""
    return {"ts": ts, "value": units.round_reading(value), "source": source, "by": by}


#: The time with no number, with no break, after which a sensor needs the user. A car
#: that sleeps, or a cloud that is down for some hours, makes no message.
GONE_AFTER = dt.timedelta(days=3)
#: The key of the odometer with the time from which its sensor has no number.
GONE_SINCE = "gone_since"


def silent(odometer: dict[str, Any], now: str) -> dict[str, Any]:
    """The odometer of a sensor that has no number *now*. It keeps the first time."""
    return {GONE_SINCE: now, **copy.deepcopy(odometer)}


def is_gone(odometer: dict[str, Any], now: str) -> bool:
    """True when the sensor of *odometer* has had no number for a long time."""
    since = odometer.get(GONE_SINCE)
    if since is None:
        return False
    return dt.datetime.fromisoformat(now) - dt.datetime.fromisoformat(since) >= (
        GONE_AFTER
    )


@dataclass(frozen=True)
class Outcome:
    """The result of 1 transition."""

    odometer: dict[str, Any]
    reading: dict[str, Any] | None = None
    issue: bool = False


def _accept(
    odometer: dict[str, Any], value: float, now: str, source: str, by: str | None
) -> Outcome:
    out = copy.deepcopy(odometer)
    out["value"] = units.round_reading(value)
    out["updated"] = now
    out["lower"] = None
    return Outcome(out, reading(value, now, source, by))


def _check_value(value: float) -> None:
    """Refuse a value that the load of the document would remove."""
    if not 0 <= value <= MAX_READING:
        raise CarKeeperError("invalid_reading", value=value)


def typed(
    odometer: dict[str, Any],
    value: float,
    now: str,
    *,
    by: str | None = None,
    source: str = MANUAL,
) -> Outcome:
    """A reading that a person typed, or the reading of a service.

    A value below the last one fails with ``odometer_decreased``. An admin corrects
    the odometer with :func:`corrected`.
    """
    _check_value(value)
    current = odometer.get("value")
    rounded = units.round_reading(value)
    if current is not None and rounded < current:
        raise CarKeeperError("odometer_decreased", value=rounded, current=current)
    return _accept(odometer, value, now, source, by)


def sensor_value(
    odometer: dict[str, Any], raw: Any, raw_unit: str | None, car_unit: str
) -> float | None:
    """The state *raw* of a sensor in the unit of the car, with the offset.

    None for a state that is not a number, for a unit that Car Keeper cannot read, and
    for a value above ``MAX_READING``. Some sensors report 4294967295 for "no value".
    """
    try:
        found = float(raw)
    except (TypeError, ValueError):
        return None
    if not 0 <= found < float("inf") or not units.known(raw_unit or car_unit):
        return None
    value = units.convert(found, raw_unit or car_unit, car_unit)
    value += float(odometer.get("offset") or 0)
    return units.round_reading(value) if value <= MAX_READING else None


def is_no_value(
    odometer: dict[str, Any], raw: Any, raw_unit: str | None, car_unit: str
) -> bool:
    """Whether the state *raw* is the same as an unavailable sensor.

    A negative number and a unit that Car Keeper cannot read are a number of a sensor
    that works, so they make no message about a sensor that is gone.
    """
    try:
        found = float(raw)
    except (TypeError, ValueError):
        return True
    if found != found or abs(found) == float("inf"):
        return True
    if found < 0 or not units.known(raw_unit or car_unit):
        return False
    return sensor_value(odometer, raw, raw_unit, car_unit) is None


def from_entity(
    odometer: dict[str, Any], raw: Any, raw_unit: str | None, car_unit: str, now: str
) -> Outcome:
    """A new state of the odometer sensor.

    *raw* is the state of the sensor and *raw_unit* its unit. A value that is not a
    number, a value that is too large, or a unit that Car Keeper cannot read, changes
    nothing (:func:`sensor_value`).
    """
    value = sensor_value(odometer, raw, raw_unit, car_unit)
    current = odometer.get("value")
    if value is None or (current is None and value < 0):
        return Outcome(copy.deepcopy(odometer))
    odometer = {k: v for k, v in odometer.items() if k != GONE_SINCE}
    if current is None or value >= current:
        if current is not None and value == current:
            out = copy.deepcopy(odometer)
            out["lower"] = None
            return Outcome(out)
        return _accept(odometer, value, now, ENTITY, None)
    out = copy.deepcopy(odometer)
    if odometer.get("lower") is None:
        # 1 lower value is noise, such as a cloud that reports an old value.
        out["lower"] = value
        return Outcome(out)
    out["lower"] = value
    return Outcome(out, issue=True)


def corrected(
    odometer: dict[str, Any],
    value: float | None,
    now: str,
    *,
    offset: float | None = None,
    by: str | None = None,
) -> Outcome:
    """An admin correction: any value, also a lower one, a new offset, or both.

    An offset alone makes no reading. It starts with the next value of the sensor.
    """
    offset = number({"offset": offset}, "offset", low=-MAX_READING, high=MAX_READING)
    if value is None:
        if offset is None:
            raise CarKeeperError("correction_empty")
        outcome = Outcome({**copy.deepcopy(odometer), "lower": None})
    else:
        _check_value(value)
        outcome = _accept(odometer, value, now, CORRECTION, by)
    if offset is not None:
        outcome.odometer["offset"] = units.round_reading(offset)
    return outcome


def bound(
    odometer: dict[str, Any], source: str, entity_id: str | None
) -> dict[str, Any]:
    """The odometer with a new source. The value and the readings stay.

    The same source changes nothing, so what Car Keeper knows of its sensor stays.
    """
    if source not in SOURCES:
        raise CarKeeperError("invalid_field", field="source")
    if source == ENTITY and not entity_id:
        raise CarKeeperError("field_required", field="entity_id")
    out = copy.deepcopy(odometer)
    if source == ENTITY and (source, entity_id) == (
        out.get("source"),
        out.get("entity_id"),
    ):
        return out
    out.pop(GONE_SINCE, None)
    out["source"] = source
    out["entity_id"] = entity_id if source == ENTITY else None
    out["lower"] = None
    return out


def add(readings: list[dict[str, Any]], new: dict[str, Any]) -> list[dict[str, Any]]:
    """The list of readings with *new* in time order.

    A sensor reading replaces a sensor reading of the same day, so a sensor keeps
    at most 1 reading a day.
    """
    out = [dict(r) for r in readings]
    if new["source"] == ENTITY:
        day = str(new["ts"])[:10]
        out = [
            r for r in out if not (r["source"] == ENTITY and str(r["ts"])[:10] == day)
        ]
    out.append(dict(new))
    out.sort(key=lambda r: moment(r["ts"]))
    return out


def is_newer(new: dict[str, Any], old: dict[str, Any]) -> bool:
    """Whether the reading of the odometer *new* is newer than the one of *old*.

    If 1 of them has no time, the higher value is the newer one, because an odometer
    only goes up.
    """
    if new["value"] is None or old["value"] is None:
        return new["value"] is not None
    if new["updated"] and old["updated"]:
        return moment(new["updated"]) > moment(old["updated"])
    return bool(new["value"] > old["value"])


#: A value that was converted to the other unit and back can differ by this much.
_ROUNDING = 0.25


def merge(rows: list[dict[str, Any]], new: dict[str, Any]) -> list[dict[str, Any]]:
    """The list of readings with the imported reading *new*, in time order.

    A reading that the list has stays as it is. Of 2 sensor readings of a day, the later
    one stays.
    """
    for row in rows:
        if (
            (row["ts"], row["source"]) == (new["ts"], new["source"])
            and abs(row["value"] - new["value"]) <= _ROUNDING
        ) or (
            row["source"] == new["source"] == ENTITY
            and str(row["ts"])[:10] == str(new["ts"])[:10]
            and moment(row["ts"]) >= moment(new["ts"])
        ):
            return rows
    return add(rows, new)


def without_hidden(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The readings with no reading of a service that is not above the one before it.

    A log stores no such reading. An import can bring back a reading that hides 1.
    """
    out: list[dict[str, Any]] = []
    for row in rows:
        if row["source"] != SERVICE or not out or row["value"] > out[-1]["value"]:
            out.append(row)
    return out


def value_at(rows: Iterable[Mapping[str, Any]], ts: Any) -> float | None:
    """The odometer at the time *ts*: the last reading of *rows* at or before it."""
    known = [r for r in rows if moment(r["ts"]) <= moment(ts)]
    return known[-1]["value"] if known else None


def is_same(value: float | None, other: float | None) -> bool:
    """Whether 2 values are the same but for the rounding of a conversion."""
    if value is None or other is None:
        return value is other
    return abs(value - other) <= _ROUNDING


def _has(
    row: Mapping[str, Any], service: Mapping[str, Any], value: float | None
) -> bool:
    """Whether *row* is the reading *value* that *service* stored."""
    return (
        row["source"] == SERVICE
        and moment(row["ts"]) == moment(service["logged"])
        and is_same(row["value"], value)
    )


def _row_of(
    rows: list[dict[str, Any]],
    old: Mapping[str, Any],
    services: Iterable[Mapping[str, Any]],
) -> dict[str, Any] | None:
    """The reading that the service *old* stored.

    An earlier version let the reading stay after an edit of the service. So a reading
    with another value is the one of *old* too, if no other service has it.
    """
    mine = [r for r in rows if _has(r, old, old.get("reading"))]
    if not mine and not old.get(FILLED):
        others = [s for s in services if s["id"] != old["id"] and s.get("logged")]
        mine = [
            r
            for r in rows
            if _has(r, old, r["value"])
            and not any(_has(r, s, s.get("reading")) for s in others)
        ]
    return mine[0] if mine else None


def _fits(rows: list[dict[str, Any]], new: dict[str, Any]) -> bool:
    """Whether *new* goes up from the reading before it, and not above the one after it.

    A correction can go down, so a reading before it can have each value.
    """
    at = moment(new["ts"])
    before = [r for r in rows if moment(r["ts"]) <= at]
    after = [r for r in rows if moment(r["ts"]) > at]
    return (not before or new["value"] > before[-1]["value"]) and (
        not after
        or after[0]["source"] == CORRECTION
        or new["value"] <= after[0]["value"]
    )


def follow_service(
    rows: list[dict[str, Any]],
    old: Mapping[str, Any],
    services: Iterable[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """The readings of a car after an edit or a delete of 1 of its services.

    *old* is the service before the change, and *services* are the services of the car
    after it. The reading of *old* goes away. Then each reading that a log stores now
    comes in, at the time of that log:

    * the new reading of the changed service
    * the reading of a later service that was not above the reading of *old*.
    """
    if not old.get("logged"):
        return rows
    services = list(services)
    mine = _row_of(rows, old, services)
    out = [r for r in rows if r is not mine]
    for service in sorted(services, key=lambda s: moment(s.get("logged"))):
        value = service.get("reading")
        if value is None or service.get(FILLED) or not service.get("logged"):
            continue
        is_old = service["id"] == old["id"]
        is_hidden = (
            mine is not None
            and value <= mine["value"]
            and moment(service["logged"]) >= moment(old["logged"])
        )
        if not (is_old or is_hidden) or any(_has(r, service, value) for r in out):
            continue
        by = mine["by"] if is_old and mine else None
        new = reading(value, service["logged"], SERVICE, by)
        if _fits(out, new):
            out = add(out, new)
    return out


def last_reading(
    odometer: dict[str, Any], old: list[dict[str, Any]], new: list[dict[str, Any]]
) -> dict[str, Any] | None:
    """The odometer after its readings went from *old* to *new*, or None for no change.

    The last reading is the odometer. With no reading left, the odometer has no value.
    An odometer that is newer than each reading of *old* stays. An import can give an
    odometer with no reading. Then only a newer and higher reading moves it.
    """
    last = new[-1] if new else {"ts": None, "value": None}
    value, updated = odometer["value"], odometer.get("updated")
    if old == new or (value, updated) == (last["value"], last["ts"]):
        return None
    if old:
        stays = bool(updated) and moment(updated) > moment(old[-1]["ts"])
    else:
        is_later = not updated or moment(last["ts"]) > moment(updated)
        stays = value is not None and not (is_later and last["value"] > value)
    if stays:
        return None
    return {
        **copy.deepcopy(odometer),
        "value": last["value"],
        "updated": last["ts"],
        "lower": None,
    }


def went_back(old: Mapping[str, Any], new: Mapping[str, Any]) -> bool:
    """Whether the odometer went from *old* back to an older or a corrected reading.

    A corrected reading of a service keeps its time. A correction of the odometer by an
    admin is a newer reading, also when its value is lower.
    """
    if old["value"] is None or not old.get("updated"):
        return False
    if new["value"] is None or not new.get("updated"):
        return True
    was, now = moment(old["updated"]), moment(new["updated"])
    return now < was or (now == was and new["value"] < old["value"])


def convert_odometer(odometer: dict[str, Any], old: str, new: str) -> dict[str, Any]:
    """The odometer in the unit *new*."""
    out = copy.deepcopy(odometer)
    for key in ("value", "offset", "lower"):
        if out.get(key) is not None:
            out[key] = convert_value(out[key], old, new)
    return out


def convert_value(value: float, old: str, new: str) -> float:
    """A stored value in the unit *new*. It stays at most ``MAX_READING``."""
    return min(units.round_reading(units.convert(value, old, new)), MAX_READING)


def convert_readings(
    readings: list[dict[str, Any]], old: str, new: str
) -> list[dict[str, Any]]:
    """The readings in the unit *new*."""
    return [{**r, "value": convert_value(r["value"], old, new)} for r in readings]
