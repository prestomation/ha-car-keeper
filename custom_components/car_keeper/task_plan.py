"""The plan that keeps Home Keeper the same as Car Keeper.

Car Keeper owns the cars, the jobs and the service history. Home Keeper owns the
reminders. Each car is 1 managed Home Keeper appliance, and each job with
``add_task`` is 1 managed Home Keeper task. :func:`plan_assets` and
:func:`plan_tasks` compare the Car Keeper document with the replies of
``list_assets`` and ``list_tasks``, and return the steps that make Home Keeper the
same. The sync (``hk_sync.py``) runs the steps, then plans again, until a plan is
empty.

A Home Keeper record is Car Keeper's when its ``managed_by`` names Car Keeper. The
link to the record of Car Keeper is ``managed_by.car_id`` for an appliance, and
``source.car_keeper.item_id`` for a task.

**The order.** :data:`TASK_STEPS` is the order of the steps of 1 plan, and
``sync_steps.NEEDS`` names the step that must work first. A step that needs the result
of another one comes in the next plan, so each plan is safe to stop at each step.

**The link.** ``hk_task_id`` of a job is the Home Keeper task that Car Keeper made for
it. A job that is off keeps its task and its link, and the task is off too. A link to a
task that is gone means that the user deleted the task, but only while the job wants
one. For a job that wants none, the plan clears the link.

**The completion of a service.** ``hk_completions`` of a service has 1 entry for each
job: the ``task_id`` and the ``ts`` of its completion. ``edit`` means that the service
changed after it, and ``old_cost`` is the cost before that change. ``open`` and ``was``
are there only while a call runs, or when its reply did not come: the completion is
maybe not there yet, or it is maybe still at the time ``was``. ``guess`` is a reading
that the user did not type. ``stale`` means that the completion has an old reading,
which Home Keeper changes only on a usage task.

**Stock.** A completion takes the linked parts of the task from the stock. A service
that is older than the task did not use parts of that task again, so its completion is
sent while the task has no links (:func:`_is_replay`).

**A job that was never done.** Home Keeper must not say that somebody did it. So no step
completes a task for the start of a job. Home Keeper counts the time limit of a usage
task from the day that the task was made. A floating task that was never done is due at
once, so a new one gets its start in ``last_completed``, which fires no completed event.
An older task that becomes floating gets its due date in a ``defers`` step, 1 time
(``hk_due`` of the job). A start that the user gave as the last service (``start.done``)
is a real completion, and a new task gets it too.

This module is pure. It imports no Home Assistant code. The caller gives the entity
id and the state of each odometer sensor, the device id of each car, the jobs that are
due and the time zone.
"""

from __future__ import annotations

import contextlib
import datetime as dt
from collections.abc import Collection, Iterable, Mapping
from typing import Any

from . import history, models, schedule
from .const import DOMAIN, ICON, NAME
from .units import convert, known, round_reading

INTEGRATION = DOMAIN

#: The task fields that the user cannot change in Home Keeper. Home Keeper drops a
#: locked field from each update, also from the owner. So only the device is locked:
#: it never changes for a car. A pass writes each other field of the job again.
TASK_LOCKED_FIELDS = ("device_id",)
#: The appliance fields that only Car Keeper changes. Home Keeper takes an owner's
#: change of a locked field only for the name, so the make, the model and the area
#: stay open, and a pass writes the value of the car again.
ASSET_LOCKED_FIELDS = ("name",)
#: The Home Keeper recurrence types that Car Keeper makes.
SENSOR = "sensor"
FLOATING = "floating"
ONE_OFF = "one-off"
#: A Home Keeper type that is never due. A task has it only between 2 updates, to clear
#: a due date (:func:`plan_tasks`).
USE = "use"
#: The attribute of the odometer sensor with the reading in the unit of the car.
READING_ATTRIBUTE = "reading"
#: The key of the part links in the ``source`` of a Home Keeper task.
SOURCE_PARTS = "parts"
#: The most part links that Home Keeper takes for 1 task.
MAX_LINKS = 20
#: The decimals of a quantity in Home Keeper.
QUANTITY_DECIMALS = 3
#: The fields of a task that the plan compares. Home Keeper adds more.
_TASK_COMPARED = (
    "name",
    "recurrence_type",
    "interval",
    "unit",
    "device_id",
    "enabled",
)
#: The kinds of task steps, in the order that the sync runs them. ``plan_tasks`` says
#: what each one does.
TASK_STEPS = (
    "deletes",
    "unlinks",
    "forgets",
    "adds",
    "binds",
    "updates",
    "marks",
    "defers",
    "records",
    "edits",
    "unseeds",
    "clears",
    "replays",
    "consumables",
    "completes",
    "arms",
    "meters",
)
#: The fields of a Home Keeper completion that Car Keeper writes or keeps.
_ENTRY_FIELDS = ("cost", "note", "who", "reading", "photo")


def managed_by(entry_id: str, **extra: Any) -> dict[str, Any]:
    """The ownership block of a Car Keeper record in Home Keeper.

    Home Keeper takes the block only when it adds the record. It shows ``display_name``
    and ``icon`` on the task and the appliance: "Managed by Car Keeper".
    """
    return {
        "integration": INTEGRATION,
        "display_name": NAME,
        "icon": ICON,
        "config_entry_id": entry_id,
        "deletion_protected": True,
        **extra,
    }


def _is_ours(record: Mapping[str, Any]) -> bool:
    owner = record.get("managed_by")
    return isinstance(owner, Mapping) and owner.get("integration") == INTEGRATION


# ── Appliances ───────────────────────────────────────────────────────────────


def desired_asset(car: Mapping[str, Any], device_id: str | None) -> dict[str, Any]:
    """The appliance fields of *car*. The VIN and the plate never go to Home Keeper.

    ``list_assets`` is open to each user of Home Keeper, and the appliance is
    there for the reminders. The VIN and the plate stay in Car Keeper. Home Keeper
    takes no empty area or device, so a car with none leaves the field out.
    """
    fields: dict[str, Any] = {
        "name": car["name"],
        "manufacturer": car.get("make") or "",
        "model": car.get("model") or "",
    }
    if car.get("area_id"):
        fields["area_id"] = car["area_id"]
    if device_id:
        fields["device_id"] = device_id
    return fields


def plan_assets(
    cars: Mapping[str, Mapping[str, Any]],
    assets: list[Mapping[str, Any]],
    *,
    device_ids: Mapping[str, str | None],
    entry_id: str,
) -> dict[str, list[dict[str, Any]]]:
    """The steps that give each car 1 appliance.

    - ``adds``: a car with a device and no appliance.
    - ``binds``: an appliance of a car that the car does not know yet.
    - ``updates``: an appliance with a field that is not the field of its car.
    - ``releases``: an appliance of a car that is gone. Its ownership is removed, so
      the user keeps the appliance and the stock of its parts.
    """
    plan: dict[str, list[dict[str, Any]]] = {
        "adds": [],
        "binds": [],
        "updates": [],
        "releases": [],
    }
    by_car: dict[str, Mapping[str, Any]] = {}
    for asset in assets:
        if not _is_ours(asset):
            continue
        car_id = asset["managed_by"].get("car_id")
        if car_id in cars and car_id not in by_car:
            by_car[car_id] = asset
        else:
            plan["releases"].append({"asset_id": asset["id"]})
    for car_id in sorted(cars):
        car = cars[car_id]
        device_id = device_ids.get(car_id)
        want = desired_asset(car, device_id)
        found = by_car.get(car_id)
        if found is None:
            # Home Keeper fixes the device of an appliance when it adds it. The
            # appliance waits for the device of the car.
            if device_id is None:
                continue
            plan["adds"].append(
                {
                    "car_id": car_id,
                    "fields": {
                        **want,
                        "managed_by": managed_by(
                            entry_id,
                            car_id=car_id,
                            locked_fields=list(ASSET_LOCKED_FIELDS),
                        ),
                    },
                }
            )
            continue
        if car.get("hk_asset_id") != found["id"]:
            plan["binds"].append({"car_id": car_id, "asset_id": found["id"]})
        changed = {
            k: v for k, v in want.items() if k != "device_id" and found.get(k) != v
        }
        if changed:
            plan["updates"].append({"asset_id": found["id"], "fields": changed})
    return plan


# ── Tasks ────────────────────────────────────────────────────────────────────


def base(item: Mapping[str, Any]) -> dict[str, Any]:
    """The date and the reading that the next limit of *item* counts from."""
    point = schedule.counts_from(item)
    return {"date": point.get("date"), "reading": point.get("reading")}


def wants_task(item: Mapping[str, Any]) -> bool:
    """Whether *item* is on, has a limit, and its user wants a Home Keeper task.

    An import and an old document can have an interval job with no interval. It is
    never due, so it has no task until it gets one.
    """
    has_limit = (
        item.get("kind") == "date"
        or item.get("interval_distance")
        or item.get("interval_months")
    )
    return bool(item.get("add_task") and item.get("enabled", True) and has_limit)


def desired_task(
    item: Mapping[str, Any],
    car: Mapping[str, Any],
    *,
    entity_id: str | None,
    device_id: str | None,
    date_limit: str | None,
) -> dict[str, Any] | None:
    """The task fields of *item*, or None when the item has no task.

    - A job with a distance interval is a usage task on the odometer sensor of
      the car. A time interval is the ``also_every`` backstop of the same task.
    - A job with only a time interval is a floating task.
    - A date job is a one-off task, due at *date_limit*. With no next due date, the
      job has no fields, and the task that it has stays as it is.

    A job with a distance interval and no odometer sensor gets no task until the
    sensor is there. A job with no limit gets none (:func:`wants_task`).
    """
    if not wants_task(item):
        return None
    fields: dict[str, Any] = {
        "name": item["name"],
        "device_id": device_id,
        "enabled": True,
    }
    months = item.get("interval_months")
    if item.get("kind") == "date":
        if date_limit is None:
            return None
        return {**fields, "recurrence_type": ONE_OFF, "due": date_limit}
    if item.get("interval_distance"):
        if entity_id is None:
            return None
        sensor: dict[str, Any] = {
            "entity_id": entity_id,
            # Home Assistant converts the state to the unit of the home. This
            # attribute stays in the unit of the car.
            "attribute": READING_ATTRIBUTE,
            "mode": "usage",
            "target": float(item["interval_distance"]),
            "unit": car.get("unit"),
        }
        if months:
            sensor["also_every"] = {"interval": int(months), "unit": "months"}
            sensor["combinator"] = "any"
        return {**fields, "recurrence_type": SENSOR, "sensor": sensor}
    return {
        **fields,
        "recurrence_type": FLOATING,
        "interval": int(months or 0),
        "unit": "months",
    }


def _sensor_differs(have: Any, want: Mapping[str, Any]) -> bool:
    if not isinstance(have, Mapping):
        return True
    keys = (
        "entity_id",
        "attribute",
        "mode",
        "target",
        "unit",
        "also_every",
        "combinator",
    )
    return any(have.get(k) != want.get(k) for k in keys)


def _task_changes(task: Mapping[str, Any], want: Mapping[str, Any]) -> dict[str, Any]:
    have = {"enabled": True, **task}
    changed = {
        k: want[k] for k in _TASK_COMPARED if k in want and have.get(k) != want[k]
    }
    # Home Keeper keeps ``due`` as a time. Car Keeper gives a date.
    if "due" in want and str(task.get("due") or "")[:10] != want["due"]:
        changed["due"] = want["due"]
    if "sensor" in want and _sensor_differs(task.get("sensor"), want["sensor"]):
        changed["sensor"] = want["sensor"]
    if task.get("recurrence_type") != want["recurrence_type"]:
        changed["recurrence_type"] = want["recurrence_type"]
    return changed


def due_by_mistake(
    task: Mapping[str, Any],
    shown: float | None,
    *,
    unit: str | None = None,
    odometer: float | None = None,
) -> bool:
    """True when Home Keeper opened *task* from an odometer in another unit.

    - Version 0.1.0b1 bound a usage task to the state of the odometer sensor, not to its
      attribute. *shown* is that state.
    - The user changed the unit of the car to *unit*. Home Keeper then reads *odometer*
      in the new unit, and compares it with a baseline in the old unit until the plan
      converts it.

    Call this only for a job that is not due. For a task of 0.1.0b1 the job must have a
    start reading too: with none, Car Keeper cannot tell.
    """
    sensor = task.get("sensor") or {}
    baseline = sensor.get("baseline")
    target = sensor.get("target")
    if sensor.get("attribute"):
        read = odometer if sensor.get("unit") != unit else None
    else:
        read = shown
    return (
        task.get("recurrence_type") == SENSOR
        and task.get("next_due") is not None
        and read is not None
        and baseline is not None
        and target is not None
        and read - baseline >= target
    )


def old_baseline(
    task: Mapping[str, Any],
    odometer: float | None,
    shown: float | None,
    unit: str | None,
) -> float | None:
    """The baseline of *task* in *unit*, the unit of the car, or None to leave it.

    This is for a job with no start reading, where Home Keeper took the baseline itself.
    A task of 0.1.0b1 took it from the state, and Home Keeper drops it when the binding
    changes, so the meter would start again from 0. After a change of the unit of the
    car, Home Keeper keeps the number of the old unit.
    """
    sensor = task.get("sensor") or {}
    baseline = sensor.get("baseline")
    if baseline is None:
        return None
    if not sensor.get("attribute"):
        if odometer is None or not shown:
            return None
        return round_reading(baseline * odometer / shown)
    old = sensor.get("unit")
    if old == unit or not known(old) or not known(unit):
        return None
    return round_reading(convert(baseline, str(old), str(unit)))


def completed_at(service: Mapping[str, Any], tz: dt.tzinfo) -> str:
    """The time of the Home Keeper completion of *service*, as ISO text.

    The time of logging when it is on the date of the service, else noon of that
    date. *tz* is the time zone of Home Assistant.
    """
    logged = str(service.get("logged") or "")
    if logged[:10] == service["date"]:
        when = dt.datetime.fromisoformat(logged)
        # An import can hold a time with no zone.
        return when.replace(tzinfo=when.tzinfo or tz).isoformat()
    return _noon(service["date"], tz)


def _noon(day: str, tz: dt.tzinfo) -> str:
    return dt.datetime.combine(dt.date.fromisoformat(day), dt.time(12), tz).isoformat()


def local_date(ts: Any, tz: dt.tzinfo) -> str | None:
    """The date of a Home Keeper time in *tz*. Home Keeper can send a time in UTC."""
    try:
        when = dt.datetime.fromisoformat(str(ts))
    except ValueError:
        return None
    if when.tzinfo is not None:
        # No service has a time on the first or the last day of the calendar.
        with contextlib.suppress(OverflowError):
            when = when.astimezone(tz)
    return when.date().isoformat()


def _start_seed(item: Mapping[str, Any], tz: dt.tzinfo) -> str | None:
    """The time of the completion that stands for the start of *item*.

    It is noon of the start, or the time that a Home Keeper user gave it (``ts``).
    """
    start = item.get("start") or {}
    day = start.get("date")
    return start.get("ts") or (_noon(day, tz) if day else None)


def is_start(item: Mapping[str, Any], ts: Any, tz: dt.tzinfo) -> bool:
    """Whether a Home Keeper completion at *ts* stands for the start of *item*."""
    at = _start_seed(item, tz)
    # Compare the local text too. The offset of an older version can be another one.
    return at is not None and (
        instant(at) == instant(ts) or at[:19] == str(ts or "")[:19]
    )


def _is_timed(want: Mapping[str, Any]) -> bool:
    """Whether Home Keeper counts a time interval from the last completion."""
    return want["recurrence_type"] == FLOATING or bool(
        (want.get("sensor") or {}).get("also_every")
    )


def _person(service: Mapping[str, Any]) -> str | None:
    """The person of *service*. Home Keeper takes only a ``person`` entity."""
    who = str(service.get("who") or "")
    return who if who.startswith("person.") else None


def _is_replay(service: Mapping[str, Any], task: Mapping[str, Any]) -> bool:
    """Whether *service* was logged before *task* was made.

    Its completion is history for a new task. It must not take parts from the stock.
    """
    try:
        logged = dt.datetime.fromisoformat(str(service.get("logged")))
        created = dt.datetime.fromisoformat(str(task.get("created")))
    except ValueError:
        return False
    if logged.tzinfo is None or created.tzinfo is None:
        return False
    return logged < created


class _Plan:
    """1 run of :func:`plan_tasks`: the inputs, the steps and the links."""

    def __init__(
        self,
        state: Mapping[str, Any],
        tasks: list[Mapping[str, Any]],
        *,
        entry_id: str,
        tz: dt.tzinfo,
        parts: Collection[tuple[str, str]] | None,
        stuck: Collection[str],
    ) -> None:
        self.state = state
        self.items: Mapping[str, Mapping[str, Any]] = state["items"]
        self.entry_id = entry_id
        self.tz = tz
        self.parts = parts
        self.stuck = stuck
        self.steps: dict[str, list[dict[str, Any]]] = {k: [] for k in TASK_STEPS}
        #: The task of each job.
        self.linked = self._link(tasks)
        #: The tasks that get a completion in this plan.
        self.pending: set[str] = set()
        # The completions that the services hold, by task and instant. Each completion
        # of a task gets its own time, so 2 services of 1 job on 1 day never share one.
        self.held: dict[str, set[str]] = {}
        for service in state["services"].values():
            for done in (service.get("hk_completions") or {}).values():
                if isinstance(done, Mapping) and done.get("task_id"):
                    times = [] if done.get("open") else [done.get("ts")]
                    times += [done["was"]] if done.get("was") else []
                    self.taken(str(done["task_id"])).update(map(instant, times))
        # Home Keeper did not take these undos yet. Without this, a new service could
        # get a completion that the next pass deletes.
        for undo in (state.get("sync") or {}).get("undo") or []:
            self.taken(str(undo["task_id"])).add(instant(undo["ts"]))

    def _link(self, tasks: list[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
        """The task of each job. A Car Keeper task of no job, or a second one, goes."""
        found: dict[str, list[Mapping[str, Any]]] = {}
        for task in tasks:
            if not _is_ours(task):
                continue
            item_id = ((task.get("source") or {}).get(DOMAIN) or {}).get("item_id")
            if isinstance(item_id, str) and item_id in self.items:
                found.setdefault(item_id, []).append(task)
            else:
                self.steps["deletes"].append({"task_id": task["id"]})
        out = {}
        for item_id, rows in found.items():
            known_id = self.items[item_id].get("hk_task_id")
            keep = next((t for t in rows if t["id"] == known_id), rows[0])
            out[item_id] = keep
            self.steps["deletes"] += [
                {"task_id": t["id"]} for t in rows if t is not keep
            ]
        return out

    def taken(self, task_id: str) -> set[str]:
        """The instants of the completions of *task_id* that a service holds."""
        return self.held.setdefault(task_id, set())

    def reading(
        self, item: Mapping[str, Any], service: Mapping[str, Any], step: dict[str, Any]
    ) -> Any:
        """The reading of *service*, or the one that *item* counts from.

        *step* gets the second one in ``guess``, because the user did not type it.
        """
        if service.get("reading") is not None:
            return service["reading"]
        step["guess"] = history.reading_at(
            service["date"],
            (self.state.get("readings") or {}).get(item["car_id"]) or [],
            [
                s
                for s in self.state["services"].values()
                if s.get("car_id") == item["car_id"]
            ],
            item.get("start"),
        )
        return step["guess"]

    # ── The task of a job ────────────────────────────────────────────────────

    def add(self, item: Mapping[str, Any], want: Mapping[str, Any]) -> None:
        """A new task, which counts from the base of its job."""
        point = base(item)
        fields = {
            **want,
            "source": {
                DOMAIN: {
                    "car_id": item["car_id"],
                    "item_id": item["id"],
                    "device_id": want["device_id"],
                }
            },
            "managed_by": managed_by(
                self.entry_id, locked_fields=list(TASK_LOCKED_FIELDS)
            ),
        }
        if want["recurrence_type"] == SENSOR and point["reading"] is not None:
            fields["sensor"] = {**want["sensor"], "baseline": point["reading"]}
        seed = self._first(item, want)
        if seed is not None:
            fields["last_completed"] = seed
        self.steps["adds"].append({"item_id": item["id"], "fields": fields})

    def _first(self, item: Mapping[str, Any], want: Mapping[str, Any]) -> str | None:
        """The time of the first completion of a new task, or None for no completion.

        For a job with a service, it is the time of the completion of that service, so
        the next plan finds it there and sends none.
        """
        kind = want["recurrence_type"]
        point = schedule.counts_from(item)
        if "service_id" in point:
            if not _is_timed(want):
                return None
            service = self.state["services"].get(point["service_id"])
            if service is None:
                return _noon(point["date"], self.tz)
            return completed_at(service, self.tz)
        if kind == FLOATING or (kind == SENSOR and point.get("done")):
            return _start_seed(item, self.tz)
        return None

    def update(
        self,
        item: Mapping[str, Any],
        task: Mapping[str, Any],
        want: Mapping[str, Any],
        *,
        odometer: float | None,
        unit: str | None,
        shown: float | None,
        overdue: bool,
    ) -> None:
        """The fields of the job that the task does not have."""
        changed = _task_changes(task, want)
        if "recurrence_type" not in changed:
            # A completion of a one-off task ends it. So the new date goes after the
            # completions, in an ``arms`` step.
            changed.pop("due", None)
        reading = base(item)["reading"]
        converted = old_baseline(task, odometer, shown, unit)
        is_bound = bool((task.get("sensor") or {}).get("attribute"))
        if (reading is not None or (is_bound and converted is not None)) and (
            not overdue
            and due_by_mistake(task, shown, unit=unit, odometer=odometer)
            and not _reached(want, odometer, reading, converted)
        ):
            self.steps["updates"].append(
                {"task_id": task["id"], "fields": {"recurrence_type": USE}}
            )
            changed["recurrence_type"] = want["recurrence_type"]
        if "sensor" in changed:
            start = reading if reading is not None else converted
            if start is not None:
                changed["sensor"] = {**changed["sensor"], "baseline": start}
        if changed:
            self.steps["updates"].append({"task_id": task["id"], "fields": changed})

    # ── The completions ──────────────────────────────────────────────────────

    def service(self, service: Mapping[str, Any]) -> None:
        """The completions of *service* that Home Keeper does not have, or has wrong."""
        done = service.get("hk_completions") or {}
        live = [i for i in service["items"] if i in self.linked]
        for item_id in live:
            task = self.linked[item_id]
            # The cost is on 1 job only, so the spend total of Home Keeper counts it 1
            # time.
            with_cost = item_id == live[0]
            mine = done.get(item_id) or {}
            if mine.get("task_id") == task["id"] and not mine.get("open"):
                self._edit(service, item_id, task, mine, with_cost=with_cost)
            else:
                self._complete(service, item_id, task, with_cost=with_cost)

    def _complete(
        self,
        service: Mapping[str, Any],
        item_id: str,
        task: Mapping[str, Any],
        *,
        with_cost: bool,
    ) -> None:
        item = self.items[item_id]
        is_replay = _is_replay(service, task)
        taken = self.taken(task["id"])
        there = _completion_times(task)
        if not is_replay:
            # The completion for the start of the job is not the one of a new service.
            there = {
                k: v for k, v in there.items() if k not in self._starts(item, task)
            }
        start_at = dt.datetime.fromisoformat(completed_at(service, self.tz))
        step = {
            "service_id": service["id"],
            "item_id": item_id,
            "task_id": task["id"],
            "seen": history.completion_view(service),
        }
        mine = (service.get("hk_completions") or {}).get(item_id) or {}
        at = instant(mine.get("ts"))
        if mine.get("task_id") == task["id"] and at not in taken:
            # The call worked, and its reply did not come.
            lost = _completion_times(task).get(at)
        else:
            lost = _lost_completion(start_at, there, taken)
        if lost is not None:
            # Home Keeper has a completion of this job that no service holds: the one
            # that a new task starts with, or one of version 0.1.0b2, which did not
            # write the time before the call. Write it now with the time of Home Keeper,
            # and do not complete the task again. The next plan compares its fields.
            taken.add(instant(lost))
            self.steps["records"].append(
                {
                    **step,
                    "completion": {"task_id": task["id"], "ts": lost, "edit": True},
                }
            )
            return
        when = self._free(start_at, task)
        fields: dict[str, Any] = {"task_id": task["id"], "completed_at": when}
        if with_cost and service.get("cost") is not None:
            fields["cost"] = service["cost"]
        if task.get("recurrence_type") == SENSOR:
            reading = self.reading(item, service, step)
            if reading is not None:
                fields["reading"] = reading
        if _person(service):
            fields["who"] = service["who"]
        if service.get("notes"):
            fields["note"] = service["notes"]
        completion: dict[str, Any] = {"task_id": task["id"], "ts": when}
        if task.get("recurrence_type") == SENSOR and "reading" not in fields:
            # Home Keeper writes the odometer of now. That is not the reading of this
            # service, so the next plan takes it out.
            completion["edit"] = True
        kind = "replays" if is_replay else "completes"
        self._send(kind, task, {**step, "fields": fields, "completion": completion})

    def _send(self, kind: str, task: Mapping[str, Any], step: dict[str, Any]) -> None:
        if kind == "replays" and task["id"] in self.stuck:
            return
        self.pending.add(task["id"])
        self.steps[kind].append(step)

    def _free(self, when: dt.datetime, task: Mapping[str, Any]) -> str:
        """The first time from *when* that no completion of *task* has."""
        taken = self.taken(task["id"])
        there = _completion_times(task)
        while instant(when.isoformat()) in taken or instant(when.isoformat()) in there:
            when += dt.timedelta(seconds=1)
        taken.add(instant(when.isoformat()))
        return when.isoformat()

    def _edit(
        self,
        service: Mapping[str, Any],
        item_id: str,
        task: Mapping[str, Any],
        mine: Mapping[str, Any],
        *,
        with_cost: bool,
    ) -> None:
        """Give a completion the fields of its service after a change of the service."""
        there = _completions(task)
        entry = there.get(instant(mine.get("ts")))
        if entry is None and mine.get("was"):
            entry = there.get(instant(mine["was"]))
        cost = service.get("cost")
        extra = (
            entry is not None
            and not with_cost
            and bool(cost)
            and entry.get("cost") == cost
        )
        is_usage = task.get("recurrence_type") == SENSOR
        is_stale = is_usage and mine.get("stale")
        if not mine.get("edit") and not extra and not is_stale:
            return
        step: dict[str, Any] = {
            "service_id": service["id"],
            "item_id": item_id,
            "task_id": task["id"],
            "ts": str(mine.get("ts")),
            "move_to": None,
            "fields": None,
            "old_cost": mine.get("old_cost"),
            "seen": history.completion_view(service),
        }
        if entry is not None:
            step["ts"] = str(entry["ts"])
            if local_date(entry["ts"], self.tz) != service["date"]:
                step["move_to"] = self._free(
                    dt.datetime.fromisoformat(completed_at(service, self.tz)), task
                )
            have = _entry_fields(entry)
            want = self._entry(step, service, task, have, with_cost=with_cost)
            # A Home Keeper user can give the other jobs of a service a cost of their
            # own. Only the cost of the service goes.
            ours = (None, cost, mine.get("old_cost"))
            if not with_cost and have.get("cost") not in ours:
                want["cost"] = have["cost"]
            if want != have:
                step["fields"] = want
            old = have.get("reading")
            if not is_usage and old is not None and old != service.get("reading"):
                step["stale"] = True
        self.steps["edits"].append(step)

    def _entry(
        self,
        step: dict[str, Any],
        service: Mapping[str, Any],
        task: Mapping[str, Any],
        have: Mapping[str, Any],
        *,
        with_cost: bool,
    ) -> dict[str, Any]:
        """All fields of a completion. Home Keeper clears each field with no value."""
        # A task that is no usage task keeps an old reading, and takes no new one.
        is_usage = task.get("recurrence_type") == SENSOR
        kept = ("photo",) if is_usage else ("photo", "reading")
        want = {k: v for k, v in have.items() if k in kept}
        if with_cost and service.get("cost") is not None:
            want["cost"] = service["cost"]
        note = str(service.get("notes") or "").strip()
        if note:
            want["note"] = note
        if service.get("who"):
            # A name that is no person is not in Home Keeper, so its person stays.
            who = _person(service) or have.get("who")
            if who:
                want["who"] = who
        if is_usage:
            reading = self.reading(self.items[step["item_id"]], service, step)
            if reading is not None:
                want["reading"] = reading
        return want

    # ── After the completions ────────────────────────────────────────────────

    def _starts(self, item: Mapping[str, Any], task: Mapping[str, Any]) -> list[str]:
        """The completions of *task* for the start of *item*, which no service holds."""
        taken = self.taken(task["id"])
        return [
            key
            for key, entry in _completions(task).items()
            if key not in taken and is_start(item, entry["ts"], self.tz)
        ]

    def start(
        self, item: Mapping[str, Any], task: Mapping[str, Any], want: Mapping[str, Any]
    ) -> None:
        """Keep the completion that stands for the start of a job correct.

        Only a new task gets one. It goes when each service of the job is older: the job
        counts from its last service then, and Home Keeper counts from the later one of
        the 2. A start that the user gave as the last service is a real completion. It
        stays, and a task that does not have it gets it.
        """
        start = item.get("start") or {}
        if task["id"] in self.pending:
            return
        taken = self.taken(task["id"])
        there = _completions(task)
        services = [key for key in there if key in taken]
        starts = self._starts(item, task)
        if start.get("done") and not starts:
            self._replay_start(item, task, want)
        for key in starts:
            if not start.get("done") and services and max(services) < key:
                self.steps["unseeds"].append(
                    {"task_id": task["id"], "ts": str(there[key]["ts"])}
                )
                return
            reading, new = there[key].get("reading"), start.get("reading")
            is_wrong = reading != new and (
                start.get("done") or None not in (reading, new)
            )
            if want["recurrence_type"] == SENSOR and is_wrong:
                # The user changed the unit of the car, or Home Keeper took the odometer
                # of now. Home Keeper clears each field that is not in the call.
                fields = {
                    k: v for k, v in _entry_fields(there[key]).items() if k != "reading"
                }
                if new is not None:
                    fields["reading"] = new
                self.steps["edits"].append(
                    {
                        "service_id": None,
                        "item_id": item["id"],
                        "task_id": task["id"],
                        "ts": str(there[key]["ts"]),
                        "move_to": None,
                        "fields": fields,
                        "seen": None,
                    }
                )

    def _replay_start(
        self, item: Mapping[str, Any], task: Mapping[str, Any], want: Mapping[str, Any]
    ) -> None:
        """Send the real last service that the user gave for the start of a job."""
        kind, at = want["recurrence_type"], str(_start_seed(item, self.tz))
        if kind not in (SENSOR, FLOATING) or task.get("recurrence_type") != kind:
            return
        if any(
            local_date(ts, self.tz) == item["start"]["date"]
            for key, ts in _completion_times(task).items()
            if key in self.taken(task["id"])
        ):
            # A service of that day says the same.
            return
        fields = {"task_id": task["id"], "completed_at": at}
        if kind == SENSOR and item["start"].get("reading") is not None:
            fields["reading"] = item["start"]["reading"]
        ids = {"service_id": None, "item_id": item["id"], "task_id": task["id"]}
        self._send("replays", task, {**ids, "fields": fields, "seen": None})

    def defer(
        self,
        item: Mapping[str, Any],
        task: Mapping[str, Any],
        want: Mapping[str, Any],
        limit: str | None,
    ) -> None:
        """Give a floating task with no history the due date of its job, 1 time.

        *limit* is that date, or None when the job is due now. Home Keeper makes such a
        task due at once, also after each change of its interval. ``hk_due`` of the job
        is the date that the task got. So a date that a user selects in Home Keeper
        stays, until the interval or the date of the job changes. The mark goes when the
        task gets a history, because without it, the task is due at once again. It also
        goes when a new interval makes the job due now, because the interval before it
        gives the same date as the mark.
        """
        is_new = any(
            s["task_id"] == task["id"]
            and {"recurrence_type", "interval"} & {*s["fields"]}
            for s in self.steps["updates"]
        )
        has_date = want["recurrence_type"] == FLOATING and not (
            task["id"] in self.pending or task.get("completions") or task.get("skips")
        )
        mark = {"task_id": task["id"], "date": limit}
        if not has_date or (is_new and limit is None):
            if item.get("hk_due"):
                self.steps["marks"].append({"item_id": item["id"]})
        elif limit is not None and item.get("hk_due") != mark:
            self.steps["defers"].append(
                {
                    "item_id": item["id"],
                    "task_id": task["id"],
                    "until": _noon(limit, self.tz),
                    "mark": mark,
                }
            )

    def links(self, item: Mapping[str, Any], task: Mapping[str, Any]) -> None:
        """The part links of the task. They wait until the old services are there."""
        have = _links(task)
        replay = {s["task_id"] for s in self.steps["replays"]}
        if task["id"] in replay:
            if have:
                self.steps["clears"].append({"task_id": task["id"], "parts": []})
            # A new service takes parts, so it waits for the links.
            self.steps["completes"] = [
                s for s in self.steps["completes"] if s["task_id"] != task["id"]
            ]
            return
        parts = task_parts(item, self.parts)
        if have != _key(parts):
            self.steps["consumables"].append({"task_id": task["id"], "parts": parts})

    def arm(self, task: Mapping[str, Any], want: Mapping[str, Any]) -> None:
        """Give a one-off task its next due date, after its completions.

        Home Keeper ends a one-off task when it is completed, and arms it again only
        when the value of ``due`` changes. So a task that Car Keeper completed, and that
        already has the next date, gets another date first.
        """
        if task.get("recurrence_type") != want["recurrence_type"]:
            return
        due = want["due"]
        step = {"task_id": task["id"], "fields": {"due": due}}
        if str(task.get("due") or "")[:10] != due:
            self.steps["arms"].append(step)
            return
        if task.get("next_due") is not None or task["id"] in self.pending:
            return
        taken = self.taken(task["id"])
        there = _completion_times(task)
        skips = [instant(s.get("ts")) for s in task.get("skips") or []]
        latest = max(there, default="")
        # A user ended the task in Home Keeper: with a skip, or with a completion that
        # did not reach Car Keeper yet. Leave it.
        if latest not in taken or latest < max(skips, default=""):
            return
        other = (dt.date.fromisoformat(due) + dt.timedelta(days=1)).isoformat()
        self.steps["arms"] += [{"task_id": task["id"], "fields": {"due": other}}, step]


def _reached(
    want: Mapping[str, Any],
    odometer: float | None,
    reading: float | None,
    converted: float | None,
) -> bool:
    """Whether the odometer is at the limit of the job, with its baseline converted."""
    start = reading if reading is not None else converted
    if start is None or odometer is None or "sensor" not in want:
        return False
    return bool(odometer - start >= want["sensor"]["target"])


def plan_tasks(
    state: Mapping[str, Any],
    tasks: list[Mapping[str, Any]],
    *,
    entity_ids: Mapping[str, str | None],
    device_ids: Mapping[str, str | None],
    date_limits: Mapping[str, str | None],
    shown: Mapping[str, float | None],
    overdue: Collection[str],
    entry_id: str,
    tz: dt.tzinfo,
    parts: Collection[tuple[str, str]] | None = None,
    stuck: Collection[str] = (),
) -> dict[str, list[dict[str, Any]]]:
    """The steps that give each job 1 task with its history, in their order.

    *date_limits* holds the next due date of each job.

    - ``deletes``: a Car Keeper task with no job, or a second task of a job.
    - ``unlinks``: a link to a task that is gone, of a job that wants no task now.
    - ``forgets``: a job whose task the user deleted in Home Keeper.
    - ``adds``: a job with ``add_task`` and no task.
    - ``binds``: a task of a job that the job does not know yet.
    - ``updates``: a task with a field that is not the field of its job, or a task of a
      job that is off or has no limit. A task that is due by mistake gets 2: Home
      Keeper clears the due date of a task that changes its type, with no completion.
      *shown* is the state of
      the odometer sensor of each car, and *overdue* the ids of the jobs that are due.
    - ``marks``: a job whose ``hk_due`` is old, because its task has a history
      or is due now.
    - ``defers``: the due date of a floating task with no history.
    - ``records``: a completion that Home Keeper has and the service does not hold.
    - ``edits``: a completion of a service that changed: its time, its fields, or none
      of them.
    - ``unseeds``: the completion for the start of a job that counts from a service.
    - ``clears``: the part links of a task that gets ``replays``.
    - ``replays``: a completion that must not take parts from the stock. A task in
      *stuck* gets none, because Home Keeper refused one. Its links and its new
      completions go on.
    - ``consumables``: a task whose parts are not the parts of its job. *parts* holds
      the parts that Home Keeper has (:func:`task_parts`).
    - ``completes``: a job of a service with no Home Keeper completion yet. The cost
      goes on the first job of the service that has a task.
    - ``arms``: the next due date of a date job.
    - ``meters``: a usage task with a baseline that is not the reading of the base.
    """
    plan = _Plan(state, tasks, entry_id=entry_id, tz=tz, parts=parts, stuck=stuck)
    steps = plan.steps
    wants: dict[str, dict[str, Any]] = {}
    for item_id in sorted(plan.items):
        item = plan.items[item_id]
        car = state["cars"].get(item["car_id"])
        if car is None:
            continue
        task = plan.linked.get(item_id)
        want = desired_task(
            item,
            car,
            entity_id=entity_ids.get(item["car_id"]),
            device_id=device_ids.get(item["car_id"]),
            date_limit=date_limits.get(item_id),
        )
        if task is None:
            if not item.get("hk_task_id"):
                if want is not None:
                    plan.add(item, want)
            elif want is not None:
                steps["forgets"].append({"item_id": item_id})
            elif not wants_task(item) or item.get("kind") == "date":
                steps["unlinks"].append({"item_id": item_id})
            continue
        if item.get("hk_task_id") != task["id"]:
            steps["binds"].append({"item_id": item_id, "task_id": task["id"]})
        if want is not None:
            wants[item_id] = want
            plan.update(
                item,
                task,
                want,
                odometer=(car.get("odometer") or {}).get("value"),
                unit=car.get("unit"),
                shown=shown.get(item["car_id"]),
                overdue=item_id in overdue,
            )
        elif not wants_task(item) and task.get("enabled", True):
            # The task keeps its history, its photos and its labels.
            steps["updates"].append(
                {"task_id": task["id"], "fields": {"enabled": False}}
            )
    for _, service in sorted(
        state["services"].items(), key=lambda kv: (kv[1]["date"], kv[0])
    ):
        plan.service(service)
    for item_id, task in sorted(plan.linked.items()):
        item = plan.items[item_id]
        want = wants.get(item_id)
        if want is not None:
            plan.start(item, task, want)
            is_due = item_id in overdue
            plan.defer(item, task, want, None if is_due else date_limits.get(item_id))
        plan.links(item, task)
        if want is None:
            continue
        if "due" in want:
            plan.arm(task, want)
        sensor = task.get("sensor") or {}
        reading = base(item)["reading"]
        if (
            want["recurrence_type"] == task.get("recurrence_type") == SENSOR
            and not _sensor_differs(sensor, want["sensor"])
            and task["id"] not in plan.pending
            and reading is not None
            and sensor.get("baseline") != reading
        ):
            steps["meters"].append({"task_id": task["id"], "baseline": reading})
    return steps


def _merged_parts(
    item: Mapping[str, Any], parts: Collection[tuple[str, str]] | None
) -> list[dict[str, Any]]:
    """The *parts* of *item*, each 1 time with the sum of its quantities.

    Home Keeper stores a quantity with :data:`QUANTITY_DECIMALS`. An exact sum such as
    3.3000000000000003 would never be equal to the 3.3 that the task has.
    """
    found: dict[tuple[str, str], float] = {}
    for part in item.get("parts") or []:
        key = (str(part["asset_id"]), str(part["part_id"]))
        quantity = part.get("quantity")
        if parts is None or key in parts:
            found[key] = found.get(key, 0) + (1 if quantity is None else quantity)
    return [
        {"asset_id": asset_id, "part_id": part_id, "quantity": quantity}
        for (asset_id, part_id), total in found.items()
        if (quantity := round(total, QUANTITY_DECIMALS)) > 0
    ]


def task_parts(
    item: Mapping[str, Any], parts: Collection[tuple[str, str]] | None
) -> list[dict[str, Any]]:
    """The part links for the task of *item*, in a list that Home Keeper takes.

    Home Keeper refuses the full list for 1 bad link: a part that is not in *parts*, a
    part that is there 2 times, a quantity of 0, or more than :data:`MAX_LINKS` links.
    """
    return _merged_parts(item, parts)[:MAX_LINKS]


def missing_parts(
    state: Mapping[str, Any], parts: Collection[tuple[str, str]]
) -> list[tuple[str, str, str]]:
    """The links that a task does not get, as ``(item_id, part_id, reason)``."""
    out = []
    for item_id, item in sorted(state["items"].items()):
        out += [
            (item_id, str(p["part_id"]), "it is gone in Home Keeper")
            for p in item.get("parts") or []
            if (str(p["asset_id"]), str(p["part_id"])) not in parts
        ]
        out += [
            (item_id, p["part_id"], f"a task takes at most {MAX_LINKS} parts")
            for p in _merged_parts(item, parts)[MAX_LINKS:]
        ]
    return out


def part_keys(assets: list[Mapping[str, Any]]) -> set[tuple[str, str]]:
    """The parts of the appliances, as ``(asset_id, part_id)``."""
    return {
        (str(asset["id"]), str(part["id"]))
        for asset in assets
        for part in asset.get("parts") or []
        if isinstance(part, Mapping) and part.get("id")
    }


def instant(value: Any) -> str:
    """A completion time as a UTC instant, so 2 spellings of 1 time are equal.

    A text that is not an ISO time with a zone stays as it is.
    """
    try:
        when = dt.datetime.fromisoformat(str(value))
    except ValueError:
        return str(value)
    if when.tzinfo is None:
        return str(value)
    try:
        return when.astimezone(dt.UTC).isoformat()
    except OverflowError:
        # A time at the first or the last day of the calendar stays as it is.
        return str(value)


#: A completion that Home Keeper has counts as the lost one of a service when its
#: time is at most this far after the time of the service.
LOST_WINDOW = dt.timedelta(minutes=1)


def _lost_completion(
    base: dt.datetime, in_home_keeper: Mapping[str, str], taken: Collection[str]
) -> str | None:
    """The ``ts`` of a completion of Home Keeper that no service holds, from *base*.

    The plan gives each completion of a task its own time, at or after the time of
    its service. So a completion that no service holds, in the window after the
    time of a service with no completion, is the one that service lost.
    """
    start = base.astimezone(dt.UTC)
    for key in sorted(in_home_keeper):
        if key in taken:
            continue
        try:
            when = dt.datetime.fromisoformat(key)
        except ValueError:
            continue
        if when.tzinfo is not None and start <= when <= start + LOST_WINDOW:
            return in_home_keeper[key]
    return None


def _completions(task: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    """The completions of a Home Keeper task by their instant."""
    return {
        instant(c.get("ts")): c
        for c in task.get("completions") or []
        if isinstance(c, Mapping)
    }


def _entry_fields(entry: Mapping[str, Any]) -> dict[str, Any]:
    """The fields of a completion that an edit must send again, or they are cleared."""
    return {k: entry[k] for k in _ENTRY_FIELDS if entry.get(k) is not None}


def _completion_times(task: Mapping[str, Any]) -> dict[str, str]:
    """The ``ts`` of each completion of a Home Keeper task by its instant."""
    return {key: str(entry.get("ts")) for key, entry in _completions(task).items()}


def _key(parts: Iterable[Mapping[str, Any]]) -> list[tuple[str, str, float]]:
    return sorted(
        (str(p["asset_id"]), str(p["part_id"]), float(p.get("quantity") or 1))
        for p in parts
    )


def _links(task: Mapping[str, Any]) -> list[tuple[str, str, float]]:
    """The part links of a Home Keeper task: ``source.parts``.

    A link with no quantity takes the per-use amount of its part. Car Keeper always
    sends a quantity, so a missing one counts as 1.
    """
    links = (task.get("source") or {}).get(SOURCE_PARTS) or []
    return _key([p for p in links if isinstance(p, Mapping)])


def _metadata(data: Mapping[str, Any], *, edit: bool) -> dict[str, Any]:
    """The service fields of a Home Keeper completion. An *edit* also clears fields."""
    out: dict[str, Any] = {}
    if isinstance(data.get("reading"), int | float):
        out["reading"] = data["reading"]
    if isinstance(data.get("cost"), int | float) or edit:
        out["cost"] = data.get("cost")
    if data.get("note") or edit:
        out["notes"] = str(data.get("note") or "")
    if data.get("who") or edit:
        out["who"] = str(data["who"]) if data.get("who") else None
    return out


def service_from_completion(
    data: Mapping[str, Any], item: Mapping[str, Any], tz: dt.tzinfo
) -> dict[str, Any]:
    """The ``log_service`` data of a Home Keeper completion of the task of *item*."""
    return {
        "items": [item["id"]],
        "date": local_date(data.get("completed_at"), tz),
        **_metadata(data, edit=False),
    }


def holder(
    state: Mapping[str, Any], task_id: str, ts: str
) -> tuple[Mapping[str, Any], str] | None:
    """The service and the job that hold the Home Keeper completion at *ts*."""
    for service in state["services"].values():
        for item_id, done in (service.get("hk_completions") or {}).items():
            same = instant(done.get("ts")) == instant(ts)
            if done.get("task_id") == task_id and same:
                return service, item_id
    return None


def service_changes(
    state: Mapping[str, Any],
    service: Mapping[str, Any],
    item_id: str,
    data: Mapping[str, Any],
    tz: dt.tzinfo,
) -> dict[str, Any]:
    """The ``update_service`` data of a completion that a Home Keeper user changed.

    *data* is the completion, with its time in ``completed_at``. The service gets the
    date, the reading, the note and the person. It gets the cost only from the job that
    holds the cost of the service, or when the service has none. Home Keeper holds only
    a person, so a name that is no person stays. A reading that Car Keeper chose
    (``guess``) is not a reading of the user, so the service does not get it.

    When a change of the service still waits for Home Keeper (``edit``), that change
    wins: the other values of the completion are old.
    """
    mine = (service.get("hk_completions") or {}).get(item_id) or {}
    if mine.get("edit"):
        return {}
    out: dict[str, Any] = {
        "date": local_date(data.get("completed_at"), tz),
        **_metadata(data, edit=True),
    }
    linked = [
        i for i in service["items"] if (state["items"].get(i) or {}).get("hk_task_id")
    ]
    if linked[:1] != [item_id] and not (
        service.get("cost") is None and out["cost"] is not None
    ):
        del out["cost"]
    if out["who"] is None and service.get("who") and not _person(service):
        del out["who"]
    if out["date"] is None:
        del out["date"]
    if service.get("reading") is None and out.get("reading") == mine.get("guess"):
        out.pop("reading", None)
    return {k: v for k, v in out.items() if service.get(k) != v}


def changed_start(
    state: Mapping[str, Any],
    item: Mapping[str, Any],
    data: Mapping[str, Any],
    tz: dt.tzinfo,
) -> dict[str, Any]:
    """The ``start`` of *item* after a Home Keeper user changed its completion.

    The user gave a date on which the job was done, so the start is a real last service
    now. With no reading in Home Keeper, a new date takes the reading that Car Keeper
    knows for it. A date that no service can have is an error.
    """
    start = item.get("start") or {}
    day = local_date(data.get("completed_at"), tz) or str(start.get("date"))
    models.date_field({"completed_at": day}, "completed_at")
    reading = data.get("reading")
    if not isinstance(reading, int | float):
        reading = start.get("reading")
        if day != start.get("date"):
            reading = history.reading_at(
                day,
                (state.get("readings") or {}).get(item["car_id"]) or [],
                [
                    s
                    for s in state["services"].values()
                    if s.get("car_id") == item["car_id"]
                ],
            )
    return {
        "date": day,
        "reading": reading,
        "done": True,
        "ts": str(data["completed_at"]),
    }


def undone_start(item: Mapping[str, Any]) -> dict[str, Any]:
    """The ``start`` of *item* after a Home Keeper user deleted its completion.

    The user says that nobody did the job then. The limits still count from that date
    when the job has no service.
    """
    return {**{k: v for k, v in item["start"].items() if k != "ts"}, "done": False}


def changed_completion(
    service: Mapping[str, Any], item: Mapping[str, Any], data: Mapping[str, Any]
) -> dict[str, Any]:
    """The ``hk_completions`` value of a completion that a Home Keeper user changed.

    A Home Keeper service call that leaves the reading out clears it. The service keeps
    its reading, because the distance limit needs it, and the sync writes it again.
    """
    out: dict[str, Any] = {"task_id": data["task_id"], "ts": data["completed_at"]}
    mine = (service.get("hk_completions") or {}).get(item["id"]) or {}
    reading, guess = data.get("reading"), mine.get("guess")
    if guess is not None and reading == guess:
        out["guess"] = guess
    if mine.get("stale"):
        out["stale"] = True
    is_known = service.get("reading") is not None or guess is not None
    if item.get("interval_distance") and is_known and reading is None:
        out["edit"] = True
    return out
