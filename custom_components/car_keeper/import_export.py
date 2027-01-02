"""The Car Keeper section of the Home Keeper export and import.

:func:`export_document` returns ``{format, version, data, skipped}``. ``data`` has
the cars, the items, the service records, the readings and the settings. It leaves
out the fields that only 1 install knows or that the code computes again, and
:data:`NOT_EXPORTED` gives the reason for each.

:func:`plan_import` reads a document and returns the records to write and a
report. It is an upsert: a record matches by its id, then a car by its VIN, then
by its name, and an item by its car and its name. It never deletes a record that
is not in the document, and it keeps each field that the document does not give. Each
record passes the same check as a stored record (``records``). The store writes the plan
(``document.import_plan``), so an import of an export gives the same document.

This module is pure. It imports no Home Assistant code.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Iterator, Mapping
from typing import Any

from . import history, models, readings, records, resolve, templates, units
from .const import UNITS
from .models import CarKeeperError

FORMAT = 1

#: The stored fields that the export leaves out, with the reason for each.
NOT_EXPORTED: dict[str, dict[str, str]] = {
    "cars": {
        "hk_asset_id": "The Home Keeper appliance id of 1 install. The sync makes it.",
        "photo": "A file of 1 install. A photo is not in the export.",
    },
    "items": {
        "hk_task_id": "The Home Keeper task id of 1 install. The sync makes it again.",
        "hk_due": "The date of a task of 1 install. The sync makes it again.",
        "notified": "The last due event that fired. The due check makes it again.",
        "last_done": "Computed again from the service records.",
    },
    "services": {
        "hk_completions": "The Home Keeper completions of 1 install.",
        "reading_filled": "A mark of a reading that the user did not type.",
    },
}

#: The fields of each record that the import reads. Each other key is dropped.
FIELDS: dict[str, tuple[str, ...]] = {
    "cars": (
        "id",
        "name",
        "make",
        "model",
        "year",
        "trim",
        "fuel",
        "unit",
        "vin",
        "plate",
        "engine_code",
        "transmission_code",
        "first_registered",
        "area_id",
        "notes",
        "lead_distance",
        "lead_days",
        "odometer",
        "created",
    ),
    "items": (
        "id",
        "car_id",
        "name",
        "kind",
        "interval_distance",
        "interval_months",
        "due_date",
        "lead_distance",
        "lead_days",
        "notes",
        "enabled",
        "add_task",
        "template_id",
        "start",
        "parts",
    ),
    "services": (
        "id",
        "car_id",
        "date",
        "reading",
        "items",
        "shop",
        "notes",
        "who",
        "cost",
        "parts_used",
        "logged",
        "origin",
    ),
}
#: The fields that can have no value. A null in each other field is a missing key.
NULLABLE: dict[str, tuple[str, ...]] = {
    "cars": ("year", "first_registered", "area_id"),
    "items": (
        "interval_distance",
        "interval_months",
        "due_date",
        "lead_distance",
        "lead_days",
        "template_id",
    ),
    "services": ("reading", "who", "cost", "logged", "origin"),
}


def export_document(state: dict[str, Any], version: str) -> dict[str, Any]:
    """The export of the whole document."""
    data: dict[str, Any] = {}
    for section, fields in FIELDS.items():
        data[section] = [
            {key: copy.deepcopy(record.get(key)) for key in fields}
            for record in sorted(state[section].values(), key=lambda r: r["id"])
        ]
    data["readings"] = {
        car_id: copy.deepcopy(rows)
        for car_id, rows in sorted(state["readings"].items())
    }
    data["settings"] = copy.deepcopy(state["settings"])
    return {"format": FORMAT, "version": version, "data": data, "skipped": {}}


def _problem(level: str, path: str, key: str, **params: Any) -> dict[str, Any]:
    return {"level": level, "path": path, "key": key, "params": params}


def _old_id(table: Mapping[str, str], value: Any) -> Any:
    """The new id for an id of 0.1.0b1, or *value*."""
    return table.get(value, value) if isinstance(value, str) else value


def _in_unit(value: Any, old: str, new: str, rounding: Callable[[float], float]) -> Any:
    """*value* in the unit *new*. A value that is not a number stays, for the check."""
    if value is None or old == new:
        return value
    try:
        return rounding(units.convert(float(value), old, new))
    except (TypeError, ValueError, OverflowError):
        return value


#: The distances of an import record: the keys with a whole number, the keys with a
#: reading, and the keys inside a dict of the record.
_INTERVALS = ("lead_distance", "interval_distance")
_READINGS = ("value", "offset", "lower", "reading")
_NESTED = ("odometer", "start")


def _convert(record: Mapping[str, Any], old: str, new: str) -> dict[str, Any]:
    """The distances of an import record in the unit *new*."""
    out = dict(record)
    for key, value in record.items():
        if key in _INTERVALS:
            out[key] = _in_unit(value, old, new, units.round_interval)
        elif key in _READINGS:
            out[key] = _in_unit(value, old, new, units.round_reading)
        elif key in _NESTED and isinstance(value, Mapping):
            out[key] = _convert(value, old, new)
    return out


class _Plan:
    """1 import: the document on 1 side, and the stored state on the other side."""

    def __init__(self, state: dict[str, Any], entity_ids: set[str], today: str) -> None:
        self.state = state
        self.entity_ids = entity_ids
        self.today = today
        self.problems: list[dict[str, Any]] = []
        self.writes: dict[str, dict[str, Any]] = {
            "cars": {},
            "items": {},
            "services": {},
        }
        self.readings: dict[str, list[dict[str, Any]]] = {}
        self.counts = {
            name: {"created": 0, "updated": 0, "unchanged": 0}
            for name in ("cars", "items", "services", "readings")
        }
        #: The stored id for each id of the document, and the unit of each car there.
        self.ids: dict[str, dict[str, str]] = {"cars": {}, "items": {}}
        self.units: dict[str, str] = {}
        #: The ids of the document with an error. A record that names one of them gets
        #: no second error.
        self.bad: dict[str, set[str]] = {"cars": set(), "items": set()}

    def add_error(self, path: str, key: str, **params: Any) -> None:
        self.problems.append(_problem("error", path, key, **params))

    def errors(self, path: str, found: records.Errors) -> bool:
        """Report each error of a record. Return whether there is one."""
        for field, err in found:
            self.add_error(f"{path}.{field}", err.key, **err.placeholders)
        return bool(found)

    def rows(
        self, data: Mapping[str, Any], section: str
    ) -> Iterator[tuple[str, dict[str, Any]]]:
        """The path and the given fields of each record of a section."""
        found = data.get(section)
        if found is not None and not isinstance(found, list):
            self.add_error(section, "import_bad_value", field=section)
            return
        for index, raw in enumerate(found or []):
            path = f"{section}[{index}]"
            if not isinstance(raw, Mapping):
                self.add_error(path, "import_not_a_record")
                continue
            if not isinstance(raw.get("id"), str) or not raw["id"]:
                # The other fields are checked too, so 1 report has each error.
                self.add_error(f"{path}.id", "import_missing_field", field="id")
                raw = {**raw, "id": ""}
            yield (
                path,
                {
                    key: copy.deepcopy(raw[key])
                    for key in FIELDS[section]
                    if raw.get(key) is not None
                    or (key in raw and key in NULLABLE[section])
                },
            )

    def known(self, section: str) -> dict[str, Any]:
        """The stored records with the records of this import on top."""
        return {**self.state[section], **self.writes[section]}

    def put(self, section: str, record_id: str, values: dict[str, Any]) -> None:
        """Plan the write of a checked record, if it changes."""
        old = self.state[section].get(record_id)
        new = {
            **copy.deepcopy(old or records.BOOKKEEPING[section]),
            **values,
            "id": record_id,
        }
        kind = "created" if old is None else "updated"
        if new == old:
            kind = "unchanged"
        else:
            self.writes[section][record_id] = new
        self.counts[section][kind] += 1

    def merged(
        self, old: dict[str, Any] | None, given: dict[str, Any]
    ) -> dict[str, Any]:
        """The stored record with the given fields on top, also inside a dict."""
        out = {**(old or {}), **given}
        for key in _NESTED:
            part = given.get(key)
            if not old or not isinstance(part, Mapping):
                continue
            out[key] = {**old[key], **part}
            if out[key].get("date") != old[key].get("date") and "ts" not in part:
                # The time of a Home Keeper completion belongs to the date before.
                out[key].pop("ts", None)
        return out

    # ── Cars: by id, then by VIN, then by name ───────────────────────────────

    def cars(self, data: Mapping[str, Any]) -> None:
        stored = self.state["cars"]
        by_vin = {c["vin"]: c["id"] for c in stored.values() if c.get("vin")}
        by_name = {resolve.normalize(c["name"]): c["id"] for c in stored.values()}
        for path, given in self.rows(data, "cars"):
            doc_id = given["id"]
            car_id = (
                doc_id
                if doc_id in stored
                else by_vin.get(str(given.get("vin") or "").strip().upper())
                or by_name.get(resolve.normalize(given.get("name")))
                or doc_id
            )
            if not self.car(path, given, car_id):
                self.bad["cars"].add(doc_id)
                continue
            self.ids["cars"][doc_id] = car_id

    def car(self, path: str, given: dict[str, Any], car_id: str) -> bool:
        """Plan 1 car. Return False for a car with an error."""
        old = self.state["cars"].get(car_id)
        before = len(self.problems)
        if old is None:
            for key in ("name", "unit", "odometer"):
                if str(given.get(key, "")).strip() == "":
                    self.add_error(f"{path}.{key}", "import_missing_field", field=key)
        unit = str(given.get("unit", old["unit"] if old else ""))
        if "unit" in given and unit not in UNITS:
            self.add_error(f"{path}.unit", "import_bad_value", field="unit")
        if len(self.problems) > before:
            return False
        if isinstance(given.get("odometer"), dict):
            # The state of a sensor belongs to 1 install.
            given["odometer"].pop(readings.GONE_SINCE, None)
        if "fuel" in given:
            given["fuel"] = _old_id(models.OLD_FUEL_IDS, given["fuel"])
        # A car of this install keeps its unit, because its other records are in it.
        keep = str(old["unit"]) if old else unit
        self.units[given["id"]] = unit
        values, found = records.check_car(
            self.merged(old, _convert(given, unit, keep)), keep, self.today
        )
        if self.errors(path, found):
            return False
        if old is not None:
            values["odometer"] = self.newest_odometer(
                given.get("odometer") or {}, values["odometer"], old["odometer"]
            )
            if values["odometer"]["entity_id"] != old["odometer"]["entity_id"]:
                values["odometer"].pop(readings.GONE_SINCE, None)
        odometer = values["odometer"]
        entity_id = odometer["entity_id"]
        known = self.entity_ids | ({old["odometer"]["entity_id"]} if old else set())
        if entity_id and entity_id not in known:
            self.problems.append(
                _problem(
                    "warning",
                    f"{path}.odometer.entity_id",
                    "import_entity_missing",
                    entity_id=entity_id,
                )
            )
            values["odometer"] = {**odometer, "source": "manual", "entity_id": None}
        self.put("cars", car_id, values)
        return True

    @staticmethod
    def newest_odometer(
        given: dict[str, Any], merged: dict[str, Any], old: dict[str, Any]
    ) -> dict[str, Any]:
        """The odometer of a stored car after the import, from the newest reading.

        *given* is the odometer of the document, and *merged* is *given* on top of the
        stored odometer *old*. A document with an older reading never takes the odometer
        back. A document with no value, or with the same reading, keeps the stored one.
        """
        same = {**merged, "value": old["value"], "updated": old["updated"]}
        if "value" not in given:
            return same
        # The time of the stored reading is not the time of the value of the document.
        new = {**merged, "updated": given.get("updated")}
        if readings.is_newer(old, new):
            return copy.deepcopy(old)
        return merged if readings.is_newer(new, old) else same

    def car_of(
        self, path: str, given: dict[str, Any], old: dict[str, Any] | None
    ) -> tuple[dict[str, Any], str] | None:
        """The car of a job or a service, and the unit of the given distances."""
        doc_car = str(given.get("car_id", old["car_id"] if old else ""))
        if doc_car in self.bad["cars"]:
            return None
        found = self.known("cars").get(self.ids["cars"].get(doc_car, doc_car))
        car: dict[str, Any] | None = found
        if car is None:
            self.add_error(f"{path}.car_id", "import_unknown_car")
            return None
        if old is not None and old["car_id"] != car["id"]:
            self.add_error(f"{path}.car_id", "import_bad_value", field="car_id")
            return None
        return car, self.units.get(doc_car, car["unit"])

    # ── Jobs: by id, then by the car and the name ────────────────────────────

    def items(self, data: Mapping[str, Any]) -> None:
        stored = self.state["items"]
        by_name = {
            (i["car_id"], resolve.normalize(i["name"])): i["id"]
            for i in stored.values()
        }
        for path, given in self.rows(data, "items"):
            doc_id = given["id"]
            owner = self.car_of(path, given, stored.get(doc_id))
            if owner is None:
                self.bad["items"].add(doc_id)
                continue
            car, unit = owner
            name = resolve.normalize(given.get("name"))
            item_id = (
                doc_id if doc_id in stored else by_name.get((car["id"], name)) or doc_id
            )
            if "template_id" in given:
                given["template_id"] = _old_id(
                    models.OLD_TEMPLATE_IDS, given["template_id"]
                )
            values, found = records.check_item(
                self.merged(stored.get(item_id), _convert(given, unit, car["unit"])),
                car,
                self.today,
            )
            limit = models.limit_error(values)
            same = [(err.key, err.placeholders) for _, err in found]
            if limit is not None and same == [(limit.key, limit.placeholders)]:
                # A load keeps such a job, so an export can have it. It is never due.
                field, err = found.pop()
                self.problems.append(
                    _problem("warning", f"{path}.{field}", err.key, **err.placeholders)
                )
            if self.errors(path, found):
                self.bad["items"].add(doc_id)
                continue
            self.ids["items"][doc_id] = item_id
            self.put("items", item_id, {**values, "car_id": car["id"]})

    # ── Service records: by id ───────────────────────────────────────────────

    def services(self, data: Mapping[str, Any]) -> None:
        jobs: dict[str, set[str]] = {}
        for item_id, item in self.known("items").items():
            jobs.setdefault(item["car_id"], set()).add(item_id)
        for path, given in self.rows(data, "services"):
            old = self.state["services"].get(given["id"])
            owner = self.car_of(path, given, old)
            if owner is None:
                continue
            car, unit = owner
            done = given.get("items")
            if isinstance(done, list):
                given["items"] = [self.ids["items"].get(str(i), str(i)) for i in done]
            values, found = records.check_service(
                self.merged(old, _convert(given, unit, car["unit"])),
                car,
                jobs.get(car["id"], set()) | self.bad["items"],
                self.today,
            )
            if not self.errors(path, found):
                self.put("services", given["id"], {**values, "car_id": car["id"]})

    # ── Readings: by the time and the source ─────────────────────────────────

    def add_readings(self, data: Mapping[str, Any]) -> None:
        sections = data.get("readings")
        if sections is not None and not isinstance(sections, Mapping):
            self.add_error("readings", "import_bad_value", field="readings")
            return
        for doc_car, rows in (sections or {}).items():
            path = f"readings.{doc_car}"
            if str(doc_car) in self.bad["cars"]:
                continue
            stored_id = self.ids["cars"].get(str(doc_car), str(doc_car))
            car = self.known("cars").get(stored_id)
            if car is None:
                self.add_error(path, "import_unknown_car")
                continue
            if not isinstance(rows, list):
                self.add_error(path, "import_bad_value", field="readings")
                continue
            unit = self.units.get(doc_car, car["unit"])
            stored = self.state["readings"].get(car["id"]) or []
            merged = list(self.readings.get(car["id"], stored))
            before = merged
            for index, raw in enumerate(rows):
                row = raw
                if isinstance(raw, Mapping):
                    row = _convert(raw, unit, car["unit"])
                try:
                    reading = records.check_reading(row)
                except CarKeeperError as err:
                    field = err.placeholders.get("field")
                    at = f"{path}[{index}]" + (f".{field}" if field else "")
                    self.add_error(at, err.key, **err.placeholders)
                    continue
                known, merged = merged, readings.merge(merged, reading)
                new = merged is not known
                self.counts["readings"]["created" if new else "unchanged"] += 1
            if merged != stored or car["id"] not in self.state["readings"]:
                self.readings[car["id"]] = merged
            if merged is not before:
                self.follow(car, merged[-1])

    def follow(self, car: dict[str, Any], last: dict[str, Any]) -> None:
        """Move the odometer of *car* to *last*, the last reading, if that is newer."""
        new = {
            **car["odometer"],
            "value": last["value"],
            "updated": last["ts"],
            "lower": None,
        }
        if not readings.is_newer(new, car["odometer"]):
            return
        if car["id"] not in self.writes["cars"]:
            self.counts["cars"]["updated"] += 1
            if car["id"] in self.ids["cars"].values():
                self.counts["cars"]["unchanged"] -= 1
        self.writes["cars"][car["id"]] = {**car, "odometer": new}

    # ── Settings ─────────────────────────────────────────────────────────────

    def settings(self, data: Mapping[str, Any]) -> dict[str, Any] | None:
        raw = data.get("settings")
        if raw is None:
            return None
        if not isinstance(raw, Mapping):
            self.add_error("settings", "import_bad_value", field="settings")
            return None
        out: dict[str, Any] = {}
        if raw.get("unit") is not None:
            out["unit"] = raw["unit"]
            if out["unit"] not in UNITS:
                self.add_error("settings.unit", "import_bad_value", field="unit")
        overrides = raw.get("templates")
        if overrides is not None:
            stored = self.state["settings"]["templates"]
            if isinstance(overrides, Mapping):
                overrides = {
                    _old_id(models.OLD_TEMPLATE_IDS, k): v for k, v in overrides.items()
                }
            try:
                out["templates"] = templates.import_overrides(stored, overrides)
            except CarKeeperError as err:
                self.add_error("settings.templates", err.key, **err.placeholders)
        return out


def plan_import(
    state: dict[str, Any], document: Any, *, entity_ids: set[str], today: str
) -> dict[str, Any]:
    """The records to write for *document*, and the report.

    The reply is ``{report, writes, readings, settings}``. ``report`` has ``ok``,
    ``counts`` (created, updated and unchanged for each section) and ``problems``.
    ``writes`` maps each section to the records to put in it.

    Each record passes the check of ``records``. With an ``error`` problem, the plan
    writes no record. A record that this install has keeps each field that the document
    does not give. Its car keeps its unit, and the distances of the document are
    converted to it. An odometer that names an entity that this install does not have
    becomes a typed odometer, with a ``warning``.
    """
    plan = _Plan(state, entity_ids, today)
    settings = None
    if not isinstance(document, Mapping) or not isinstance(
        document.get("data"), Mapping
    ):
        plan.add_error("", "import_not_a_document")
    elif not isinstance(document.get("format"), int) or document["format"] > FORMAT:
        plan.add_error("format", "import_format_too_new", format=document.get("format"))
    else:
        data = document["data"]
        # A job needs its car, and a service record needs its jobs.
        plan.cars(data)
        plan.items(data)
        plan.services(data)
        plan.add_readings(data)
        settings = plan.settings(data)
    ok = not any(p["level"] == "error" for p in plan.problems)
    return {
        "report": {"ok": ok, "counts": plan.counts, "problems": plan.problems},
        "writes": plan.writes if ok else {},
        "readings": plan.readings if ok else {},
        "settings": settings if ok else None,
    }


def apply_plan(state: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    """The document with *plan* written. ``last_done`` follows from the history."""
    out = copy.deepcopy(state)
    for section, rows in plan["writes"].items():
        out[section].update(copy.deepcopy(rows))
    out["readings"].update(copy.deepcopy(plan["readings"]))
    if plan.get("settings"):
        out["settings"] = {**out["settings"], **plan["settings"]}
    out["items"].update(
        history.refresh(
            out["items"], out["services"], list(out["items"]), out["readings"]
        )
    )
    return out
