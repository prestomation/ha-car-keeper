"""The rules of the Car Keeper document: what each change does to the other records.

``store.py`` is the 1 write path. It checks that a record exists, calls a function of
this module, saves the document and fires the events. Each function here changes the
document in place and returns the events of the change, in order.

- A change of the unit of a car converts each value of that car, 1 time.
- A change of a car applies its fields, then its odometer source, then its unit.
- A delete of a car deletes its jobs, service records and readings. A delete of a job
  takes it off its service records, which stay.
- Each change of a service record or a reading computes ``last_done`` again.
- The reading of a service follows its service, and the odometer is the last reading.
  A reading that Car Keeper took from the odometer follows it too.
- A change of a service that Home Keeper must follow goes in the ``sync`` queues, or
  gets ``edit: true`` on its completions. A change from Home Keeper queues no undo.
- An import that changes a service changes its Home Keeper completions too.
- A change of the settings keeps each starter job and each key that it leaves out.
- Each due point of a job fires 1 event. A change of the unit is no new due point.

The caller gives the ids and the time. This module is pure. It imports no Home Assistant
code.
"""

from __future__ import annotations

import copy
import datetime as dt
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from . import (
    events,
    history,
    import_export,
    models,
    projections,
    readings,
    task_plan,
    templates,
    units,
)
from .const import (
    EVENT_CAR_ADDED,
    EVENT_CAR_REMOVED,
    EVENT_CAR_UPDATED,
    EVENT_DATA_IMPORTED,
    EVENT_ITEM_ADDED,
    EVENT_ITEM_DUE_SOON,
    EVENT_ITEM_OVERDUE,
    EVENT_ITEM_REMOVED,
    EVENT_ITEM_UPDATED,
    EVENT_ODOMETER_UPDATED,
    EVENT_SERVICE_LOGGED,
    EVENT_SERVICE_REMOVED,
    EVENT_SERVICE_UPDATED,
    EVENT_SETTINGS_UPDATED,
    HOME_KEEPER_ORIGIN,
    UNITS,
)
from .models import CarKeeperError
from .schedule import OK, OVERDUE

Event = tuple[str, dict[str, Any]]


def _rows(state: Mapping[str, Any], section: str, car_id: str) -> list[dict[str, Any]]:
    return [r for r in state[section].values() if r.get("car_id") == car_id]


def refresh_last_done(state: dict[str, Any], car_id: str) -> None:
    """Compute ``last_done`` of each job of a car again.

    A service or a reading can give another job the reading that it counts from
    (``history.reading_at``), so this never computes only 1 job.
    """
    state["items"].update(
        history.refresh(
            state["items"],
            state["services"],
            [i["id"] for i in _rows(state, "items", car_id)],
            state["readings"],
        )
    )


# ── Cars ─────────────────────────────────────────────────────────────────────


def add_car(
    state: dict[str, Any],
    data: dict[str, Any],
    *,
    car_id: str,
    new_id: Callable[[], str],
    today: str,
    now: str,
    starter: Iterable[str] = (),
    names: Mapping[str, str] | None = None,
    due_dates: Mapping[str, str] | None = None,
    by: str | None = None,
    origin: str | None = None,
) -> list[Event]:
    """Add a car, its first reading and the selected starter jobs."""
    car = models.build_car(
        data,
        car_id=car_id,
        today=today,
        default_unit=state["settings"]["unit"],
    )
    source = data.get("odometer_source") or readings.MANUAL
    car["odometer"] = readings.bound(
        car["odometer"], source, data.get("odometer_entity_id")
    )
    items = _starter_jobs(
        state,
        car,
        starter,
        new_id=new_id,
        today=today,
        names=names,
        due_dates=due_dates,
    )
    state["cars"][car_id] = car
    fired = [(EVENT_CAR_ADDED, events.car_event_data(car, origin))]
    fired += _add_items(state, items, origin)
    value = car["odometer"]["value"]
    if value is not None:
        first = readings.reading(value, now, readings.MANUAL, by)
        state["readings"][car_id] = [first]
        car["odometer"]["updated"] = now
        fired.append(
            (EVENT_ODOMETER_UPDATED, events.odometer_event_data(car, first, origin))
        )
    return fired


def update_car(
    state: dict[str, Any],
    car_id: str,
    data: dict[str, Any],
    *,
    origin: str | None = None,
) -> list[Event] | None:
    """Change the fields of a car, its unit or the source of its odometer.

    The fields of *data* are in the old unit. Return None when nothing changes.
    """
    car = state["cars"][car_id]
    unit = car["unit"] if data.get("unit") is None else data["unit"]
    if unit not in UNITS:
        raise CarKeeperError("invalid_field", field="unit")
    new, changed = models.update_car(car, data)
    if "odometer_source" in data or "odometer_entity_id" in data:
        new["odometer"] = readings.bound(
            car["odometer"],
            data.get("odometer_source") or car["odometer"]["source"],
            data.get("odometer_entity_id", car["odometer"]["entity_id"]),
        )
        if new["odometer"] != car["odometer"]:
            changed.append("odometer")
    if unit != car["unit"]:
        change_unit(state, new, unit)
        changed.append("unit")
    if not changed:
        return None
    state["cars"][car_id] = new
    event = events.changed_data(events.car_event_data(new, origin), sorted(changed))
    return [(EVENT_CAR_UPDATED, event)]


def change_unit(state: dict[str, Any], car: dict[str, Any], unit: str) -> None:
    """Write *car* with *unit*, and convert each value of the car 1 time."""
    old = car["unit"]
    car_id = car["id"]

    def _whole(record: dict[str, Any], key: str) -> None:
        if record.get(key) is not None:
            value = units.round_interval(units.convert(record[key], old, unit))
            record[key] = min(value, models.MAX_INTERVAL)

    def _reading(record: dict[str, Any]) -> None:
        if record.get("reading") is not None:
            record["reading"] = readings.convert_value(record["reading"], old, unit)

    told = [
        item
        for item in _rows(state, "items", car_id)
        if item.get("notified") and item["notified"]["key"] == _due_key(state, item)
    ]
    car["unit"] = unit
    car["odometer"] = readings.convert_odometer(car["odometer"], old, unit)
    _whole(car, "lead_distance")
    state["cars"][car_id] = car
    state["readings"][car_id] = readings.convert_readings(
        state["readings"].get(car_id) or [], old, unit
    )
    for item in _rows(state, "items", car_id):
        _whole(item, "interval_distance")
        _whole(item, "lead_distance")
        _reading(item.get("start") or {})
    for service in _rows(state, "services", car_id):
        _reading(service)
        mark_edited(service)
    refresh_last_done(state, car_id)
    for item in told:
        # ``refresh_last_done`` can put a new record in the place of the job.
        new = state["items"][item["id"]]
        # Only the distance is the same point in another unit. *car* can also have a new
        # warning window, which can move the due date.
        distance = _due_key(state, new).partition("|")[0]
        date = new["notified"]["key"].partition("|")[2]
        new["notified"] = {**new["notified"], "key": f"{distance}|{date}"}


def delete_car(
    state: dict[str, Any], car_id: str, *, origin: str | None
) -> list[Event]:
    """Delete a car with its items, service records and readings.

    Each record fires its own event. The parts that the services used do not go back in
    stock, because the car did use them.
    """
    fired: list[Event] = []
    for item in _rows(state, "items", car_id):
        del state["items"][item["id"]]
        fired.append((EVENT_ITEM_REMOVED, events.item_event_data(item, origin)))
    for service in _rows(state, "services", car_id):
        del state["services"][service["id"]]
        fired.append(
            (EVENT_SERVICE_REMOVED, events.service_event_data(service, origin))
        )
    state["readings"].pop(car_id, None)
    car = state["cars"].pop(car_id)
    fired.append((EVENT_CAR_REMOVED, events.car_event_data(car, origin)))
    return fired


def write_reading(
    state: dict[str, Any],
    car_id: str,
    outcome: readings.Outcome,
    *,
    origin: str | None,
) -> list[Event]:
    """Write the result of an odometer transition to a car."""
    car = {**state["cars"][car_id], "odometer": outcome.odometer}
    state["cars"][car_id] = car
    if outcome.reading is None:
        return []
    state["readings"][car_id] = readings.add(
        state["readings"].get(car_id) or [], outcome.reading
    )
    refresh_last_done(state, car_id)
    return [
        (
            EVENT_ODOMETER_UPDATED,
            events.odometer_event_data(car, outcome.reading, origin),
        )
    ]


def _follow_service(
    state: dict[str, Any], old: Mapping[str, Any], *, origin: str | None
) -> list[Event]:
    """Change the readings and the odometer after a change of the service *old*.

    The services of *state* are the ones after the change. Without this, a wrong reading
    of a service stays the odometer after its correction. The caller computes
    ``last_done``.
    """
    car_id = old["car_id"]
    before = state["readings"].get(car_id) or []
    after = readings.follow_service(before, old, _rows(state, "services", car_id))
    return _set_readings(state, car_id, after, origin=origin)


def _set_readings(
    state: dict[str, Any],
    car_id: str,
    after: list[dict[str, Any]],
    *,
    origin: str | None,
) -> list[Event]:
    """Store the readings *after*. The odometer and its copies follow."""
    car = state["cars"][car_id]
    before = state["readings"].get(car_id) or []
    state["readings"][car_id] = after
    fired: list[Event] = []
    odometer = readings.last_reading(car["odometer"], before, after)
    if odometer is not None:
        car = {**car, "odometer": odometer}
        state["cars"][car_id] = car
        last = after[-1] if after else {"value": None, "source": None}
        data = events.odometer_event_data(car, last, origin)
        fired.append((EVENT_ODOMETER_UPDATED, data))
    return fired + _follow_odometer(state, car_id, before, after, origin=origin)


def _follow_odometer(
    state: dict[str, Any],
    car_id: str,
    before: list[dict[str, Any]],
    after: list[dict[str, Any]],
    *,
    origin: str | None,
) -> list[Event]:
    """Change the readings that Car Keeper took from the odometer.

    The readings of the car went from *before* to *after*. A service with no typed
    reading has the odometer of its time (``models.FILLED``), and a new job counts from
    the odometer of its day. With a wrong value there, a job is due much too late. A
    start that the user typed with the same value looks the same, so it changes too. Its
    job is then due earlier, never later.
    """
    fired: list[Event] = []
    for service in _rows(state, "services", car_id):
        logged = service.get("logged")
        if not service.get(models.FILLED) or not logged:
            continue
        old = readings.value_at(before, logged)
        value = readings.value_at(after, logged)
        if value == old or not readings.is_same(service["reading"], old):
            continue
        new = {**copy.deepcopy(service), "reading": value}
        if value is None:
            del new[models.FILLED]
        mark_edited(new, history.completion_view(service))
        state["services"][service["id"]] = new
        data = events.service_event_data(new, origin)
        fired.append((EVENT_SERVICE_UPDATED, events.changed_data(data, ["reading"])))
    gone = [r for r in before if r not in after]
    for item in _rows(state, "items", car_id):
        start = item.get("start") or {}
        reading = start.get("reading")
        taken = [
            r["ts"]
            for r in gone
            if readings.is_same(reading, r["value"])
            and str(r["ts"])[:10] <= start["date"]
        ]
        if start.get("done") or not taken:
            continue
        value = readings.value_at(after, taken[-1])
        if value == reading:
            continue
        new = {**item, "start": {**start, "reading": value}}
        state["items"][item["id"]] = new
        data = events.item_event_data(new, origin)
        fired.append((EVENT_ITEM_UPDATED, events.changed_data(data, ["start"])))
    return fired


def correct_odometer(
    state: dict[str, Any],
    car_id: str,
    value: float | None,
    *,
    now: str,
    offset: float | None = None,
    by: str | None = None,
    origin: str | None = None,
) -> list[Event] | None:
    """Write an admin correction: any value, a new offset, or both.

    An offset alone makes no reading. Return None when nothing changes.
    """
    car = state["cars"][car_id]
    outcome = readings.corrected(car["odometer"], value, now, offset=offset, by=by)
    if outcome.reading is None and outcome.odometer == car["odometer"]:
        return None
    fired = write_reading(state, car_id, outcome, origin=origin)
    if outcome.reading is not None:
        return fired
    data = events.car_event_data(state["cars"][car_id], origin)
    return [(EVENT_CAR_UPDATED, events.changed_data(data, ["odometer"]))]


# ── Jobs ─────────────────────────────────────────────────────────────────────


def _starter_jobs(
    state: Mapping[str, Any],
    car: dict[str, Any],
    template_ids: Iterable[str],
    *,
    new_id: Callable[[], str],
    today: str,
    names: Mapping[str, str] | None,
    due_dates: Mapping[str, str] | None,
) -> list[dict[str, Any]]:
    """The selected starter jobs for *car*, which can be a car that is not added yet."""
    plans = templates.items_for(
        template_ids,
        unit=car["unit"],
        overrides=state["settings"]["templates"],
        names=names or {},
        due_dates=due_dates,
    )
    return [
        models.build_item(
            plan["data"],
            item_id=new_id(),
            car=car,
            today=today,
            template_id=plan["template_id"],
        )
        for plan in plans
    ]


def _add_items(
    state: dict[str, Any], items: list[dict[str, Any]], origin: str | None
) -> list[Event]:
    state["items"].update({item["id"]: item for item in items})
    return [(EVENT_ITEM_ADDED, events.item_event_data(i, origin)) for i in items]


def add_item(
    state: dict[str, Any],
    car_id: str,
    data: dict[str, Any],
    *,
    item_id: str,
    today: str,
    origin: str | None = None,
) -> list[Event]:
    """Add a maintenance item to a car."""
    item = models.build_item(
        data,
        item_id=item_id,
        car=state["cars"][car_id],
        today=today,
        readings=state["readings"].get(car_id) or [],
        services=_rows(state, "services", car_id),
    )
    return _add_items(state, [item], origin)


def apply_templates(
    state: dict[str, Any],
    car_id: str,
    template_ids: Iterable[str],
    *,
    new_id: Callable[[], str],
    today: str,
    names: Mapping[str, str] | None = None,
    due_dates: Mapping[str, str] | None = None,
    origin: str | None = None,
) -> list[Event]:
    """Add the selected starter jobs to a car."""
    items = _starter_jobs(
        state,
        state["cars"][car_id],
        template_ids,
        new_id=new_id,
        today=today,
        names=names,
        due_dates=due_dates,
    )
    return _add_items(state, items, origin)


def update_item(
    state: dict[str, Any],
    item_id: str,
    data: dict[str, Any],
    *,
    origin: str | None = None,
) -> list[Event] | None:
    """Change the fields of an item. Return None when nothing changes.

    No field of an item changes its ``last_done``.
    """
    new, changed = models.update_item(state["items"][item_id], data)
    if not changed:
        return None
    state["items"][item_id] = new
    event = events.changed_data(events.item_event_data(new, origin), changed)
    return [(EVENT_ITEM_UPDATED, event)]


def delete_item(
    state: dict[str, Any], item_id: str, *, origin: str | None
) -> list[Event]:
    """Delete an item. The service records keep their history."""
    item = state["items"].pop(item_id)
    for service in _rows(state, "services", item["car_id"]):
        service["items"] = [i for i in service["items"] if i != item_id]
        (service.get("hk_completions") or {}).pop(item_id, None)
    return [(EVENT_ITEM_REMOVED, events.item_event_data(item, origin))]


def forget_task(
    state: dict[str, Any], item_id: str, *, origin: str | None
) -> list[Event]:
    """The user deleted the Home Keeper task of a job: stop the task."""
    item = state["items"][item_id]
    had = item["add_task"]
    item["hk_task_id"] = None
    item["add_task"] = False
    if not had:
        return []
    data = events.changed_data(events.item_event_data(item, origin), ["add_task"])
    return [(EVENT_ITEM_UPDATED, data)]


# ── Service records ──────────────────────────────────────────────────────────


def log_service(
    state: dict[str, Any],
    car_id: str,
    data: dict[str, Any],
    *,
    service_id: str,
    today: str,
    now: str,
    by: str | None = None,
    origin: str | None = None,
    hk_completions: Mapping[str, dict[str, Any]] | None = None,
) -> list[Event]:
    """Add a service record and mark its jobs done.

    A reading above the odometer moves the odometer to it. A service that comes from a
    Home Keeper completion gives *hk_completions*, so the sync does not complete the
    task again.
    """
    car = state["cars"][car_id]
    service = models.build_service(
        data,
        service_id=service_id,
        car=car,
        items=state["items"],
        today=today,
        now=now,
        origin=origin,
    )
    service["hk_completions"] = {k: dict(v) for k, v in (hk_completions or {}).items()}
    fired = [(EVENT_SERVICE_LOGGED, events.service_event_data(service, origin))]
    state["services"][service_id] = service
    value = car["odometer"].get("value")
    reading = service["reading"]
    if reading is not None and (value is None or reading > value):
        outcome = readings.typed(
            car["odometer"], reading, now, by=by, source=readings.SERVICE
        )
        fired += write_reading(state, car_id, outcome, origin=origin)
    _queue_stock(state, [], service["parts_used"])
    refresh_last_done(state, car_id)
    return fired


def update_service(
    state: dict[str, Any],
    service_id: str,
    data: dict[str, Any],
    *,
    today: str,
    origin: str | None = None,
    hk_completions: Mapping[str, dict[str, Any]] | None = None,
) -> list[Event] | None:
    """Change a service record. Return None when nothing changes.

    The sync sends the change to the Home Keeper completions of the service. A change
    that comes from a Home Keeper completion gives it in *hk_completions*, so the sync
    sends it only to the completions of the other jobs.
    """
    service = state["services"][service_id]
    car = state["cars"][service["car_id"]]
    new, changed = models.update_service(service, data, car, state["items"], today)
    if "parts_used" in data:
        parts = models.clean_parts(data["parts_used"])
        if parts != service.get("parts_used"):
            new["parts_used"] = parts
            changed.append("parts_used")
    if not changed and not hk_completions:
        return None
    held = service.get("hk_completions") or {}
    gone = [i for i in service["items"] if i not in new["items"]]
    new["hk_completions"] = {k: dict(v) for k, v in held.items() if k not in gone}
    seen = history.completion_view(service)
    if history.completion_view(new) != seen:
        mark_edited(new, seen)
    for item_id, completion in (hk_completions or {}).items():
        mine = held.get(item_id) or {}
        # A change of the user that is not in Home Keeper yet still goes there. So does
        # the reading that goes when the date of a service changes.
        is_open = mine.get("edit") or ("reading" in changed and "reading" not in data)
        edit = {"edit": True} if is_open else {}
        if "old_cost" in mine:
            edit["old_cost"] = mine["old_cost"]
        new["hk_completions"][item_id] = {**completion, **edit}
    if origin != HOME_KEEPER_ORIGIN:
        _queue_undo(state, service, gone)
    _queue_stock(state, service.get("parts_used", []), new.get("parts_used", []))
    state["services"][service_id] = new
    moved = []
    if "reading" in changed:
        moved = _follow_service(state, service, origin=origin)
    refresh_last_done(state, service["car_id"])
    if not changed:
        return []
    event = events.changed_data(events.service_event_data(new, origin), sorted(changed))
    return [(EVENT_SERVICE_UPDATED, event), *moved]


def delete_service(
    state: dict[str, Any], service_id: str, *, origin: str | None = None
) -> list[Event]:
    """Delete a service record. Its parts go back in stock. Its reading goes away."""
    service = state["services"].pop(service_id)
    if origin != HOME_KEEPER_ORIGIN:
        _queue_undo(state, service, service["items"])
    _queue_stock(state, service.get("parts_used", []), [])
    moved = _follow_service(state, service, origin=origin)
    refresh_last_done(state, service["car_id"])
    removed = (EVENT_SERVICE_REMOVED, events.service_event_data(service, origin))
    return [removed, *moved]


# ── The Home Keeper sync ─────────────────────────────────────────────────────


def mark_edited(service: dict[str, Any], seen: Mapping[str, Any] | None = None) -> None:
    """Ask the sync to write the Home Keeper completions of *service* again.

    *seen* is the service before its change (``history.completion_view``).
    """
    now = history.completion_view(service)
    for completion in (service.get("hk_completions") or {}).values():
        history.mark_edited(completion, seen or now, now)


def _undo(state: dict[str, Any], completion: Mapping[str, Any]) -> None:
    # A move that waits for its reply can have the completion at 1 of 2 times.
    state["sync"]["undo"] += [
        {"task_id": completion["task_id"], "ts": ts}
        for ts in (completion["ts"], completion.get("was"))
        if ts
    ]


def _queue_undo(
    state: dict[str, Any], service: Mapping[str, Any], item_ids: Iterable[str]
) -> None:
    """Ask the sync to delete the Home Keeper completions of *item_ids*."""
    done = service.get("hk_completions") or {}
    for item_id in item_ids:
        if item_id in done:
            _undo(state, done[item_id])


def _queue_stock(
    state: dict[str, Any],
    before: list[dict[str, Any]],
    after: list[dict[str, Any]],
) -> None:
    """Ask the sync to move the part counts from *before* to *after*."""
    for (asset_id, part_id), delta in history.stock_moves(before, after).items():
        state["sync"]["stock"].append(
            {"asset_id": asset_id, "part_id": part_id, "delta": delta}
        )


def set_completion(
    state: dict[str, Any],
    service_id: str,
    item_id: str,
    completion: Mapping[str, Any],
    *,
    seen: Mapping[str, Any] | None = None,
) -> bool:
    """Write the Home Keeper completion of 1 job. Return True if it needs a save.

    *seen* is the service that the completion has (``history.completion_view``). A
    change of the service after that is sent in the next pass. If the service or its job
    is gone by now, the completion is undone. A completion with ``open`` waits for the
    reply of its call, so it needs no save: after a restart, the plan finds a lost
    completion by its time.
    """
    service = state["services"].get(service_id)
    if service is None or item_id not in service["items"]:
        _undo(state, completion)
        return True
    out = dict(completion)
    now = history.completion_view(service)
    if seen is not None and seen != now:
        history.mark_edited(out, seen, now)
    service.setdefault("hk_completions", {})[item_id] = out
    return not completion.get("open")


def log_completion(
    state: dict[str, Any],
    item_id: str,
    data: Mapping[str, Any],
    *,
    tz: dt.tzinfo,
    service_id: str,
    today: str,
    now: str,
) -> list[Event] | None:
    """A user completed a task in Home Keeper: log a service.

    Return None when a service has the completion already, or when the job is gone.
    """
    item = state["items"].get(item_id)
    done = {"task_id": str(data["task_id"]), "ts": str(data["completed_at"])}
    if item is None or task_plan.holder(state, done["task_id"], done["ts"]):
        return None
    # An undo before the next pass makes the task due at once, so the date goes now.
    item["hk_due"] = None
    return log_service(
        state,
        item["car_id"],
        task_plan.service_from_completion(data, item, tz),
        service_id=service_id,
        today=today,
        now=now,
        origin=HOME_KEEPER_ORIGIN,
        hk_completions={item_id: done},
    )


def change_completion(
    state: dict[str, Any],
    service_id: str,
    item_id: str,
    data: Mapping[str, Any],
    *,
    tz: dt.tzinfo,
    today: str,
) -> list[Event] | None:
    """A user moved or edited a completion in Home Keeper: change its service.

    Return None when nothing changes, or when the service or the job is gone.
    """
    service = state["services"].get(service_id)
    if service is None or item_id not in service["items"]:
        return None
    done = task_plan.changed_completion(service, state["items"][item_id], data)
    return update_service(
        state,
        service_id,
        task_plan.service_changes(state, service, item_id, data, tz),
        today=today,
        origin=HOME_KEEPER_ORIGIN,
        hk_completions={item_id: done},
    )


def change_start(
    state: dict[str, Any],
    item_id: str,
    start: dict[str, Any],
    *,
    origin: str | None = None,
) -> list[Event] | None:
    """A Home Keeper user changed the completion for the start of a job.

    Return None when nothing changes, or when the job is gone.
    """
    item = state["items"].get(item_id)
    if item is None or item["start"] == start:
        return None
    item["start"] = start
    refresh_last_done(state, item["car_id"])
    data = events.item_event_data(state["items"][item_id], origin)
    return [(EVENT_ITEM_UPDATED, events.changed_data(data, ["start"]))]


def remove_completion(
    state: dict[str, Any], task_id: str, ts: str, *, today: str
) -> list[Event] | None:
    """A user undid a completion in Home Keeper: take its job off the service.

    A service with no job left is deleted. Return None when no service has it.
    """
    held = task_plan.holder(state, task_id, ts)
    if held is None:
        return None
    service, item_id = held
    items = [i for i in service["items"] if i != item_id]
    if not items:
        return delete_service(state, service["id"], origin=HOME_KEEPER_ORIGIN)
    return update_service(
        state, service["id"], {"items": items}, today=today, origin=HOME_KEEPER_ORIGIN
    )


# ── Settings ─────────────────────────────────────────────────────────────────


def set_settings(
    state: dict[str, Any], changes: Mapping[str, Any], *, origin: str | None = None
) -> list[Event] | None:
    """Change the settings. Return None when nothing changes.

    The ``templates`` of *changes* go on top of the stored ones
    (``templates.merge_overrides``).
    """
    settings = state["settings"]
    new = {**settings, **changes}
    if "templates" in changes:
        new["templates"] = templates.merge_overrides(
            settings["templates"], changes["templates"]
        )
    changed = sorted(k for k, v in new.items() if settings.get(k) != v)
    if not changed:
        return None
    state["settings"] = new
    return [(EVENT_SETTINGS_UPDATED, events.settings_event_data(changed, origin))]


# ── Import ───────────────────────────────────────────────────────────────────


def import_plan(
    state: dict[str, Any], plan: dict[str, Any], *, origin: str | None = None
) -> list[Event]:
    """Write a checked import plan (``import_export.plan_import``).

    The sync sends a changed service to its Home Keeper completions, as after a change
    of the user. The parts of an import are history, so they move no stock.
    """
    before = state["services"]
    corrected = []
    state.update(import_export.apply_plan(state, plan))
    for service_id, service in state["services"].items():
        old = before.get(service_id)
        if old is None or old == service:
            continue
        gone = [i for i in old["items"] if i not in service["items"]]
        _queue_undo(state, old, gone)
        for item_id in gone:
            (service.get("hk_completions") or {}).pop(item_id, None)
        is_moved = any(service[key] != old[key] for key in ("date", "reading"))
        if is_moved and old.get(models.FILLED):
            # The import gave the reading, so a new date does not take it away. A mark
            # that only the import has belongs to its reading.
            service.pop(models.FILLED, None)
        seen = history.completion_view(old)
        if seen != history.completion_view(service):
            mark_edited(service, seen)
        if service["reading"] != old["reading"]:
            corrected.append(old)
    # The import has 1 event, also for an odometer that moves.
    for car_id in plan["readings"]:
        rows = readings.without_hidden(state["readings"][car_id])
        if rows != state["readings"][car_id]:
            _set_readings(state, car_id, rows, origin=origin)
            refresh_last_done(state, car_id)
    for old in corrected:
        _follow_service(state, old, origin=origin)
        refresh_last_done(state, old["car_id"])
    counts = plan["report"]["counts"]
    return [(EVENT_DATA_IMPORTED, events.data_imported_event_data(counts, origin))]


# ── The due check ────────────────────────────────────────────────────────────


def _key(evaluation: Mapping[str, Any]) -> str:
    return f"{evaluation['distance_limit']}|{evaluation['date_limit']}"


def _due_key(state: dict[str, Any], item: dict[str, Any]) -> str:
    """The due point of *item*. It does not use the day or the daily distance."""
    return _key(projections.evaluate_item(state, item, "2000-01-01", None))


def check_due(state: dict[str, Any], day: str) -> list[Event] | None:
    """The ``item_due_soon`` and ``item_overdue`` events, 1 time for each due point.

    Return None when the document does not change.
    """
    fired: list[Event] = []
    dirty = False
    for car_id, car in state["cars"].items():
        summary = projections.car_summary(state, car_id, day)
        for item_id, evaluation in summary["items"].items():
            item = state["items"][item_id]
            status = evaluation["status"]
            mark = None if status == OK else {"status": status, "key": _key(evaluation)}
            if item.get("notified") == mark:
                continue
            item["notified"] = mark
            dirty = True
            if status != OK:
                name = EVENT_ITEM_OVERDUE if status == OVERDUE else EVENT_ITEM_DUE_SOON
                fired.append((name, events.due_event_data(car, item, evaluation)))
    return fired if dirty else None
