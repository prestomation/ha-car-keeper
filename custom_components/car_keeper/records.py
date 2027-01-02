"""The check of a full stored record, for an import and for a load.

An import and a stored file can hold a record that no builder of ``models`` made. Each
check here runs the rules of those builders on a full record. It returns the record
with each field in its correct type, and 1 error for each field that is not valid. A
field with an error has a safe value in the returned record.

* An import reports the errors and writes no record (``import_export.plan_import``).
* A load keeps the returned record, so 1 bad field never stops a read
  (:func:`repair`).

A correct record comes back with no change.

This module is pure. It imports no Home Assistant code. The caller passes ``today``.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Collection, Mapping
from datetime import datetime
from typing import Any

from . import history, models, readings, schedule, templates, units
from .const import UNITS
from .models import CarKeeperError

MAX_READING = models.MAX_READING
#: The bookkeeping fields of a record, with their start value.
BOOKKEEPING: dict[str, dict[str, Any]] = {
    "cars": {"hk_asset_id": None, "photo": None},
    "items": {
        "hk_task_id": None,
        "hk_due": None,
        "notified": None,
        "last_done": None,
    },
    "services": {"hk_completions": {}},
}
#: The path of a field in its record, and the error of that field.
Errors = list[tuple[str, CarKeeperError]]
#: For the field name of an error: the key to change, and its safe value.
Fixes = dict[str, tuple[str, Any]]

_CAR_FIXES: Fixes = {
    **{key: (key, None) for key in (*models.CAR_FIELDS, "created")},
    "name": ("name", "?"),
    # An unknown fuel does not make the car a gasoline car.
    "fuel": ("fuel", "other"),
}
_ODOMETER_FIXES: Fixes = {
    **{
        key: (key, None)
        for key in ("value", "updated", "offset", "lower", readings.GONE_SINCE)
    },
    "source": ("source", readings.MANUAL),
    "entity_id": ("source", readings.MANUAL),
}
_ITEM_FIXES: Fixes = {
    **{key: (key, None) for key in models.ITEM_FIELDS},
    "name": ("name", "?"),
    # ``quantity`` is the field of an error in 1 part of the list.
    "quantity": ("parts", None),
}
_START_FIXES: Fixes = {key: (key, None) for key in ("date", "reading", "ts")}
_SERVICE_FIXES: Fixes = {
    **{key: (key, None) for key in models.SERVICE_FIELDS},
    "parts_used": ("parts_used", None),
    "quantity": ("parts_used", None),
    "logged": ("logged", None),
}


def _collect(
    build: Callable[[dict[str, Any]], dict[str, Any]],
    data: Mapping[str, Any],
    fixes: Fixes,
) -> tuple[dict[str, Any], Errors]:
    """The reply of *build*, and the error of each field that *build* refused.

    A builder stops at its first error. So each refused field gets its safe value, and
    the builder runs again. A text that is too long keeps its first part.
    """
    data = dict(data)
    errors: Errors = []
    for _ in range(2 * len(fixes)):
        try:
            return build(data), errors
        except CarKeeperError as err:
            key, value = fixes[err.placeholders["field"]]
            if err.key == "field_too_long":
                value = str(data[key]).strip()[: int(err.placeholders["limit"])]
            data[key] = value
            errors.append((key, err))
    raise AssertionError("a safe value is not valid")


def _stamp(data: Mapping[str, Any], key: str) -> str | None:
    """A time in ISO 8601, or None when it is empty."""
    value = data.get(key)
    if value is None or value == "":
        return None
    try:
        datetime.fromisoformat(value)
        day = schedule.parse_date(value)
    except (TypeError, ValueError):
        raise CarKeeperError("invalid_field", field=key) from None
    models.day_in_range(day, key)
    return str(value)


def _word(value: Any) -> str | None:
    """An id or a marker as text, or None when it is empty."""
    return str(value) if value else None


# ── Cars ─────────────────────────────────────────────────────────────────────


def _odometer_values(data: dict[str, Any]) -> dict[str, Any]:
    source = models.choice(data, "source", readings.SOURCES, readings.MANUAL)
    entity_id = models.text(data, "entity_id") if source == readings.ENTITY else None
    if entity_id == "":
        raise CarKeeperError("field_required", field="entity_id")
    value = models.number(data, "value", high=MAX_READING)
    offset = models.number(data, "offset", low=-MAX_READING, high=MAX_READING)
    lower = models.number(data, "lower", low=-MAX_READING, high=MAX_READING)
    gone = _stamp(data, readings.GONE_SINCE) if source == readings.ENTITY else None
    return {
        "source": source,
        "entity_id": entity_id,
        "value": None if value is None else units.round_reading(value),
        "updated": _stamp(data, "updated"),
        "offset": units.round_reading(offset or 0),
        "lower": None if lower is None else units.round_reading(lower),
        **({readings.GONE_SINCE: gone} if gone else {}),
    }


def check_car(
    record: Mapping[str, Any], unit: str, today: str
) -> tuple[dict[str, Any], Errors]:
    """The stored fields of a car in *unit*, without the bookkeeping fields."""

    def build(data: dict[str, Any]) -> dict[str, Any]:
        created = models.date_field(data, "created") or today
        return {**models.car_values(data, unit), "created": created}

    values, errors = _collect(build, record, _CAR_FIXES)
    odometer = record.get("odometer")
    if not isinstance(odometer, Mapping):
        errors.append(("odometer", CarKeeperError("invalid_field", field="odometer")))
        odometer = {}
    values["unit"] = unit
    values["odometer"], more = _collect(_odometer_values, odometer, _ODOMETER_FIXES)
    return values, errors + [(f"odometer.{key}", err) for key, err in more]


# ── Jobs ─────────────────────────────────────────────────────────────────────


def check_item(
    record: Mapping[str, Any], car: Mapping[str, Any], today: str
) -> tuple[dict[str, Any], Errors]:
    """The stored fields of a job of *car*, without the bookkeeping fields.

    A job with no limit has an error, and it stays a job with no limit. It is never due
    until an admin gives it an interval or a date.
    """
    # A null switch is a key that the document did not have. It gets the default.
    data = {
        k: v
        for k, v in record.items()
        if v is not None or k not in ("enabled", "add_task")
    }

    def build(fields: dict[str, Any]) -> dict[str, Any]:
        return models.item_values(fields, need_limit=False)

    def build_start(fields: dict[str, Any]) -> dict[str, Any]:
        ts = _stamp(fields, "ts")
        return {
            "date": models.date_field(fields, "date") or today,
            "reading": models.number(fields, "reading", high=MAX_READING),
            # A start of an older version has no ``done``.
            **({"done": bool(fields["done"])} if "done" in fields else {}),
            **({"ts": ts} if ts else {}),
        }

    values, errors = _collect(build, data, _ITEM_FIXES)
    limit = models.limit_error(values)
    if limit is not None and not errors:
        errors.append((limit.placeholders.get("field", "interval_months"), limit))
    start = record.get("start")
    if start is None:
        start = {"reading": car["odometer"]["value"]}
    elif not isinstance(start, Mapping):
        errors.append(("start", CarKeeperError("invalid_field", field="start")))
        start = {}
    values["start"], more = _collect(build_start, start, _START_FIXES)
    values["template_id"] = _word(record.get("template_id"))
    return values, errors + [(f"start.{key}", err) for key, err in more]


# ── Service records ──────────────────────────────────────────────────────────


def check_service(
    record: Mapping[str, Any],
    car: dict[str, Any],
    item_ids: Collection[str],
    today: str,
) -> tuple[dict[str, Any], Errors]:
    """The stored fields of a service record of *car*, without the bookkeeping fields.

    *item_ids* are the ids of the jobs of the car. A record with no date has an error,
    and gets the day when it was logged.
    """

    def build(data: dict[str, Any]) -> dict[str, Any]:
        logged = _stamp(data, "logged")
        return {
            **models.service_values(data, car, {}, (logged or today)[:10]),
            "parts_used": models.clean_parts(data.get("parts_used") or []),
            "logged": logged,
        }

    values, errors = _collect(build, {**record, "items": []}, _SERVICE_FIXES)
    if record.get("date") in (None, ""):
        errors.append(("date", CarKeeperError("import_missing_field", field="date")))
    done = record.get("items") or []
    if not isinstance(done, list):
        errors.append(("items", CarKeeperError("invalid_field", field="items")))
        done = []
    values["items"] = [i for i in dict.fromkeys(map(str, done)) if i in item_ids]
    if any(str(i) not in item_ids for i in done):
        errors.append(("items", CarKeeperError("import_unknown_item")))
    values["origin"] = _word(record.get("origin"))
    return values, errors


# ── Readings ─────────────────────────────────────────────────────────────────


def check_reading(row: Any) -> dict[str, Any]:
    """1 stored reading. Raise for a row that is not a reading."""
    if not isinstance(row, Mapping):
        raise CarKeeperError("import_not_a_record")
    data = dict(row)
    ts = _stamp(data, "ts")
    value = models.number(data, "value", high=MAX_READING)
    for key, found in (("ts", ts), ("value", value)):
        if found is None:
            raise CarKeeperError("import_missing_field", field=key)
    assert ts is not None and value is not None
    source = models.choice(data, "source", readings.READING_SOURCES, readings.MANUAL)
    return readings.reading(value, ts, source, models.text(data, "by") or None)


# ── The load ─────────────────────────────────────────────────────────────────


def _good_readings(rows: Any) -> list[dict[str, Any]]:
    out = []
    for row in rows:
        try:
            out.append(check_reading(row))
        except CarKeeperError:
            continue
    return out


def _good_overrides(overrides: Mapping[str, Any]) -> dict[str, Any]:
    out = {}
    for template_id, override in overrides.items():
        try:
            templates.clean_overrides({template_id: override})
        except CarKeeperError as err:
            if err.key == "interval_required" and "enabled" in override:
                out[template_id] = templates.usable(template_id, override)
            continue
        out[template_id] = override
    return out


def repair(state: dict[str, Any], today: str) -> tuple[dict[str, Any], list[str]]:
    """The document *state* with each record correct, and the names of the repairs.

    *state* comes from ``models.normalize_state``. A field that is not valid gets a
    safe value. A record that is not a dict, and a record of a car that is not there,
    goes away, because no surface can show it. A correct document has no repair.
    """
    out = copy.deepcopy(state)
    changed: list[str] = []
    cars, items = out["cars"], out["items"]

    def keep(section: str, record_id: str, values: dict[str, Any] | None) -> None:
        old = out[section][record_id]
        if values is None:
            del out[section][record_id]
            changed.append(f"{section}.{record_id}")
            return
        new = {**BOOKKEEPING[section], **old, **values, "id": record_id}
        # A bookkeeping field of a newer version is not a repair.
        keys = [
            k
            for k, v in new.items()
            if (k not in old and k not in BOOKKEEPING[section])
            or (k in old and old[k] != v)
        ]
        changed.extend(f"{section}.{record_id}.{k}" for k in sorted(keys))
        out[section][record_id] = new

    def car_of(record: Any) -> dict[str, Any] | None:
        if not isinstance(record, Mapping):
            return None
        found: dict[str, Any] | None = cars.get(str(record.get("car_id")))
        return found

    for car_id, record in list(cars.items()):
        if not isinstance(record, Mapping):
            keep("cars", car_id, None)
            continue
        unit = record.get("unit")
        good = unit if unit in UNITS else out["settings"]["unit"]
        keep("cars", car_id, check_car(record, good, today)[0])
    for item_id, record in list(items.items()):
        car = car_of(record)
        keep("items", item_id, check_item(record, car, today)[0] if car else None)
    for service_id, record in list(out["services"].items()):
        car = car_of(record)
        if car is None:
            keep("services", service_id, None)
            continue
        ids = {i for i, item in items.items() if item["car_id"] == car["id"]}
        keep("services", service_id, check_service(record, car, ids, today)[0])
    for car_id, rows in list(out["readings"].items()):
        good_rows = _good_readings(rows)
        if car_id not in cars:
            del out["readings"][car_id]
            changed.append(f"readings.{car_id}")
        elif good_rows != rows:
            out["readings"][car_id] = good_rows
            changed.append(f"readings.{car_id}")
    overrides = out["settings"]["templates"]
    out["settings"]["templates"] = _good_overrides(overrides)
    if out["settings"]["templates"] != overrides:
        changed.append("settings.templates")
    items.update(history.refresh(items, out["services"], list(items), out["readings"]))
    return out, changed
