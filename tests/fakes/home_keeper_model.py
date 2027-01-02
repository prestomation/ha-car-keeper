"""The rules of Home Keeper that Car Keeper depends on, with no Home Assistant.

:class:`HomeKeeperModel` holds the tasks and the appliances. It refuses, stores and
counts as Home Keeper does (``custom_components/home_keeper/`` there: ``models.py``,
``recurrence.py``, ``sensor_tasks.py`` and ``store.py``). The stateful unit test uses it
directly, and the fake integration of the component tier has it behind its services. So
the 2 tiers cannot accept a call that Home Keeper refuses, in 2 different ways.

It has the task types and the fields that Car Keeper uses. Where the minimum version and
a later version differ, it does what the minimum version does.
"""

from __future__ import annotations

import calendar
import copy
import datetime as dt
import itertools
from collections.abc import Callable
from typing import Any

SENSOR, FLOATING, ONE_OFF, USE = "sensor", "floating", "one-off", "use"
TYPES = (SENSOR, FLOATING, ONE_OFF, USE)
METADATA = ("note", "cost", "photo", "who", "reading")
RESERVED_SOURCES = ("part", "parts", "problem_sensor", "buy")
#: The fields of the schedule. A change of the type drops the ones of the old type.
SCHEDULE = ("interval", "unit", "due", "sensor")
MAX_LINKS = 20


class Refused(Exception):
    """Home Keeper refused the call."""


def instant(text: str) -> dt.datetime:
    """A stored time."""
    return dt.datetime.fromisoformat(text)


def add_months(when: dt.datetime, months: int) -> dt.datetime:
    """*when* plus some months, at most the last day of the month."""
    month = when.month - 1 + months
    year, month = when.year + month // 12, month % 12 + 1
    day = min(when.day, calendar.monthrange(year, month)[1])
    return when.replace(year=year, month=month, day=day)


def _rounded(quantity: float) -> float:
    """A part quantity as Home Keeper stores it: with 3 decimals."""
    return round(quantity, 3)


class HomeKeeperModel:
    """The store of Home Keeper.

    *now* gives the time, with the zone of Home Assistant. *read* gives the number of
    an attribute of an entity, or None. *fire* takes each event, with no prefix in its
    name.
    """

    def __init__(
        self,
        now: Callable[[], dt.datetime],
        *,
        read: Callable[[str, str | None], float | None] = lambda entity, attr: None,
        fire: Callable[[str, dict[str, Any]], None] = lambda event, data: None,
    ) -> None:
        self.now = now
        self.read = read
        self._fire = fire
        self.tasks: dict[str, dict[str, Any]] = {}
        self.assets: dict[str, dict[str, Any]] = {}
        self._ids = itertools.count(1)

    def _id(self, prefix: str) -> str:
        return f"{prefix}{next(self._ids)}"

    # ── Help ─────────────────────────────────────────────────────────────────

    def _task(self, task_id: str) -> dict[str, Any]:
        if task_id not in self.tasks:
            raise Refused(f"unknown task: {task_id}")
        return self.tasks[task_id]

    def _asset(self, asset_id: str) -> dict[str, Any]:
        if asset_id not in self.assets:
            raise Refused(f"unknown asset: {asset_id}")
        return self.assets[asset_id]

    def part(self, asset_id: str, part_id: str) -> dict[str, Any] | None:
        """A part of an appliance, or None."""
        parts = (self.assets.get(asset_id) or {}).get("parts") or []
        return next((p for p in parts if p["id"] == part_id), None)

    def when(self, value: Any) -> dt.datetime:
        """A time of a call. A time with no zone is in the zone of Home Assistant."""
        if not value:
            return self.now()
        if not isinstance(value, dt.datetime):
            value = dt.datetime.fromisoformat(str(value))
        if value.tzinfo is None:
            value = value.replace(tzinfo=self.now().tzinfo)
        return value

    def _event(self, event: str, task: dict[str, Any], **extra: Any) -> None:
        keys = ("name", "device_id", "recurrence_type", "source", "managed_by")
        data = {"task_id": task["id"], **{k: task.get(k) for k in keys}, **extra}
        self._fire(event, copy.deepcopy(data))

    @staticmethod
    def _is_usage(task: dict[str, Any]) -> bool:
        return task["recurrence_type"] == SENSOR and bool(task.get("sensor"))

    def _metadata(self, task: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
        out = {
            k: data[k].strip() if isinstance(data[k], str) else data[k]
            for k in METADATA
            if data.get(k) not in (None, "")
        }
        if "reading" in out and not self._is_usage(task):
            raise Refused("reading is only valid for a sensor task")
        if out.get("cost", 0) < 0:
            raise Refused("cost must be >= 0")
        return out

    @staticmethod
    def _latest_decision(task: dict[str, Any]) -> dt.datetime | None:
        stamps = [instant(s["ts"]) for s in task["skips"]]
        if task["last_completed"]:
            stamps.append(instant(task["last_completed"]))
        return max(stamps, default=None)

    def _next_due(self, task: dict[str, Any]) -> str:
        if task["recurrence_type"] == ONE_OFF:
            return str(task["due"])
        last = task["last_completed"]
        if not last:
            return self.now().isoformat()
        base = instant(last).astimezone(self.now().tzinfo)
        return add_months(base, int(task["interval"])).isoformat()

    def _find(self, task: dict[str, Any], ts: str) -> dict[str, Any] | None:
        return next((c for c in task["completions"] if c["ts"] == ts), None)

    def _rewinds(
        self, task: dict[str, Any], previous: str | None, moment: dt.datetime
    ) -> bool:
        if task["last_completed"] == previous:
            return False
        skipped = max((instant(s["ts"]) for s in task["skips"]), default=None)
        return skipped is None or skipped < moment

    def _set_last(self, task: dict[str, Any]) -> None:
        latest = max(
            task["completions"], key=lambda c: instant(c["ts"]), default={"ts": None}
        )
        task["last_completed"] = latest["ts"]

    # ── Tasks ────────────────────────────────────────────────────────────────

    def _fields(self, data: dict[str, Any]) -> dict[str, Any]:
        """The fields of a task that Home Keeper stores for its type."""
        kind = data.get("recurrence_type")
        if kind not in TYPES:
            raise Refused(f"unknown recurrence_type: {kind!r}")
        if not str(data.get("name") or "").strip():
            raise Refused("name is required")
        out = {
            "name": str(data["name"]).strip(),
            "recurrence_type": kind,
            "device_id": data.get("device_id"),
            "enabled": bool(data.get("enabled", True)),
        }
        if kind == FLOATING:
            if int(data.get("interval") or 0) < 1 or data.get("unit") != "months":
                raise Refused("interval must be >= 1, and the unit months")
            out.update(interval=int(data["interval"]), unit="months")
        elif kind == ONE_OFF:
            out["due"] = self.when(data.get("due")).isoformat()
        elif kind == SENSOR:
            sensor = data.get("sensor")
            if not isinstance(sensor, dict) or not sensor.get("entity_id"):
                raise Refused("a sensor task needs a sensor")
            if sensor.get("mode") != "usage" or float(sensor.get("target") or 0) <= 0:
                raise Refused("sensor.target must be > 0")
            out["sensor"] = {k: v for k, v in sensor.items() if v is not None}
        return out

    def add_task(self, data: dict[str, Any]) -> dict[str, Any]:
        """Make a task. ``last_completed`` gives it a first completion at that time."""
        data = copy.deepcopy(data)
        source = data.get("source") or {}
        if set(source) & set(RESERVED_SOURCES):
            raise Refused("source has a reserved key")
        task: dict[str, Any] = {
            "id": self._id("t"),
            "created": self.now().isoformat(),
            "last_completed": None,
            "next_due": None,
            "completions": [],
            "skips": [],
            "source": source,
            "managed_by": data.get("managed_by"),
            **self._fields(data),
        }
        if data.get("last_completed"):
            baseline = (task.get("sensor") or {}).get("baseline")
            self._record(
                task,
                self.when(data["last_completed"]),
                {} if baseline is None else {"reading": baseline},
            )
        elif task["recurrence_type"] in (FLOATING, ONE_OFF):
            task["next_due"] = self._next_due(task)
        self.tasks[task["id"]] = task
        self._event("task_created", task)
        return task

    def update_task(self, task_id: str, updates: dict[str, Any]) -> None:
        """Change some fields of a task."""
        old = self._task(task_id)
        locked = (old.get("managed_by") or {}).get("locked_fields") or []
        updates = {k: v for k, v in copy.deepcopy(updates).items() if k not in locked}
        old_type = old["recurrence_type"]
        candidate = {k: updates.get(k, old.get(k)) for k in (*SCHEDULE, "name")}
        candidate["recurrence_type"] = updates.get("recurrence_type", old_type)
        candidate["device_id"] = updates.get("device_id", old.get("device_id"))
        candidate["enabled"] = updates.get("enabled", old["enabled"])
        new_type = candidate["recurrence_type"]
        if new_type != old_type:
            # A stored value of the old type is stale.
            candidate.update(due=updates.get("due"), sensor=updates.get("sensor"))
        fields = self._fields(candidate)
        task = {**old, **fields}
        if new_type != old_type:
            for key in SCHEDULE:
                if key not in fields:
                    task.pop(key, None)
        was, sensor = old.get("sensor") or {}, task.get("sensor")
        if (
            new_type == old_type == SENSOR
            and "baseline" not in sensor
            and was.get("baseline") is not None
            and all(was.get(k) == sensor.get(k) for k in ("entity_id", "attribute"))
        ):
            sensor["baseline"] = was["baseline"]
        if new_type == old_type == ONE_OFF and instant(old["due"]) == instant(
            task["due"]
        ):
            task["due"] = old["due"]
        changed = [
            k
            for k in ("recurrence_type", *SCHEDULE)
            if k in updates and task.get(k) != old.get(k)
        ]
        if new_type in (FLOATING, ONE_OFF):
            if changed:
                task["next_due"] = self._next_due(task)
        elif new_type != old_type or new_type == USE:
            task["next_due"] = None
        if task != old:
            # In place, so a test can hold the task.
            old.clear()
            old.update(task)
            self._event("task_updated", old)

    def delete_task(self, task_id: str, *, force: bool = False) -> None:
        """Delete a task. One that another integration protects needs *force*."""
        task = self._task(task_id)
        if (task.get("managed_by") or {}).get("deletion_protected") and not force:
            raise Refused("the task is protected")
        del self.tasks[task_id]
        self._event("task_deleted", task)

    def skip_task(self, task_id: str) -> None:
        """A user skips a task that is due."""
        task = self._task(task_id)
        task["skips"].append({"ts": self.now().isoformat()})
        if task["recurrence_type"] == FLOATING:
            task["next_due"] = add_months(self.now(), task["interval"]).isoformat()
        else:
            task["next_due"] = None

    def snooze_task(self, task_id: str, until: Any, origin: str | None = None) -> None:
        """Move the due date of a task, with no change of its history."""
        task = self._task(task_id)
        if task["next_due"] is None:
            raise Refused("the task is not due")
        task["next_due"] = self.when(until).isoformat()
        self._event("task_snoozed", task, origin=origin)

    def set_due_today(self, task_id: str, origin: str | None = None) -> None:
        """Make a task due now, with no change of its history."""
        task = self._task(task_id)
        if task["next_due"] is None:
            raise Refused("the task is not due")
        task["next_due"] = self.now().isoformat()
        self._event("task_due_today_set", task, origin=origin)

    def set_task_consumable(self, task_id: str, parts: list[dict[str, Any]]) -> None:
        """Link parts to a task. A part that is not there refuses the whole list."""
        task = self._task(task_id)
        if len(parts) > MAX_LINKS:
            raise Refused("too many consumables")
        seen = set()
        for link in parts:
            key = (link.get("asset_id"), link.get("part_id"))
            self._asset(str(key[0]))
            if self.part(str(key[0]), str(key[1])) is None:
                raise Refused(f"asset {key[0]!r} has no part {key[1]!r}")
            if key in seen:
                raise Refused("the part is in the list twice")
            # Home Keeper rounds, and then it refuses a quantity of 0.
            if link.get("quantity") is not None and _rounded(link["quantity"]) <= 0:
                raise Refused("quantity must be greater than zero")
            seen.add(key)
        source = {k: v for k, v in task["source"].items() if k != "parts"}
        if parts:
            source["parts"] = [
                {**p, "quantity": _rounded(p["quantity"])}
                if p.get("quantity") is not None
                else dict(p)
                for p in parts
            ]
        if source != task["source"]:
            task["source"] = source
            self._event("task_updated", task)

    def set_task_meter(self, task_id: str, baseline: float) -> None:
        """Set the start of a usage task."""
        task = self._task(task_id)
        if not self._is_usage(task):
            raise Refused("the task has no meter")
        task["sensor"]["baseline"] = float(baseline)
        self._event("task_updated", task)

    # ── Completions ──────────────────────────────────────────────────────────

    def _record(
        self, task: dict[str, Any], when: dt.datetime, metadata: dict[str, Any]
    ) -> dict[str, Any]:
        """Write a completion, and the next due date that it gives."""
        entry = {"ts": when.isoformat(), **metadata}
        latest = max((instant(c["ts"]) for c in task["completions"]), default=None)
        is_backfill = latest is not None and when < latest
        task["completions"] = [
            c for c in task["completions"] if c["ts"] != entry["ts"]
        ] + [entry]
        if not is_backfill:
            task["last_completed"] = entry["ts"]
        if task["recurrence_type"] != FLOATING:
            task["next_due"] = None
        elif not is_backfill:
            task["next_due"] = self._next_due(task)
        return entry

    def complete_task(
        self,
        task_id: str,
        completed_at: Any = None,
        origin: str | None = None,
        **data: Any,
    ) -> None:
        """Record a completion. It takes the linked parts from the stock."""
        task = self._task(task_id)
        when = self.when(completed_at)
        metadata = self._metadata(task, data)
        if self._is_usage(task) and "reading" not in metadata:
            sensor = task["sensor"]
            live = self.read(sensor["entity_id"], sensor.get("attribute"))
            if live is not None:
                metadata["reading"] = live
        latest = self._latest_decision(task)
        entry = self._record(task, when, metadata)
        if self._is_usage(task) and (latest is None or when >= latest):
            entry["meter_start"] = task["sensor"].get("baseline")
            task["sensor"]["baseline"] = metadata.get("reading")
        for link in task["source"].get("parts") or []:
            part = self.part(link["asset_id"], link["part_id"])
            if part is None or part.get("stock") is None:
                continue
            before = part["stock"]
            part["stock"] = _rounded(max(0, before - (link.get("quantity") or 1)))
            if part["stock"] != before:
                entry.setdefault("stock_drawn", []).append(
                    {
                        "asset_id": link["asset_id"],
                        "part_id": link["part_id"],
                        "quantity": _rounded(before - part["stock"]),
                    }
                )
        self._event(
            "task_completed",
            task,
            completed_at=entry["ts"],
            origin=origin,
            **{k: entry[k] for k in METADATA if k in entry},
        )

    def delete_completion(
        self, task_id: str, ts: str, origin: str | None = None
    ) -> None:
        """Undo a completion. Its parts go back to the stock. An unknown one is fine."""
        task = self._task(task_id)
        entry = self._find(task, ts)
        if entry is None:
            return
        latest = self._latest_decision(task)
        was_latest = latest is not None and latest == instant(ts)
        previous = task["last_completed"]
        task["completions"] = [c for c in task["completions"] if c["ts"] != ts]
        self._set_last(task)
        if self._rewinds(task, previous, instant(ts)):
            if task["recurrence_type"] == FLOATING:
                task["next_due"] = self._next_due(task)
            elif task["recurrence_type"] == ONE_OFF:
                is_open = not task["completions"]
                task["next_due"] = self._next_due(task) if is_open else None
        if self._is_usage(task) and was_latest:
            last = self._find(task, str(task["last_completed"])) or {}
            task["sensor"]["baseline"] = entry.get("meter_start", last.get("reading"))
        for drawn in entry.get("stock_drawn") or []:
            part = self.part(drawn["asset_id"], drawn["part_id"])
            if part is not None and part.get("stock") is not None:
                part["stock"] = _rounded(part["stock"] + drawn["quantity"])
        self._event("task_uncompleted", task, ts=ts, origin=origin)

    def move_completion(self, task_id: str, old_ts: str, new_completed_at: Any) -> None:
        """Change the time of a completion. This sends 2 events and no origin."""
        task = self._task(task_id)
        entry = self._find(task, old_ts)
        if entry is None:
            raise Refused(f"no completion at {old_ts!r}")
        when = self.when(new_completed_at)
        new_ts = when.isoformat()
        previous = task["last_completed"]
        task["completions"] = [
            c for c in task["completions"] if c["ts"] not in (old_ts, new_ts)
        ] + [{**entry, "ts": new_ts}]
        self._set_last(task)
        if self._rewinds(task, previous, max(instant(old_ts), when)):
            if task["recurrence_type"] == FLOATING:
                task["next_due"] = self._next_due(task)
            elif task["recurrence_type"] == ONE_OFF:
                task["next_due"] = None
        self._event("task_uncompleted", task, ts=old_ts, origin=None)
        self._event(
            "task_completed",
            task,
            completed_at=new_ts,
            origin=None,
            **{k: entry[k] for k in METADATA if k in entry},
        )

    def update_completion(self, task_id: str, ts: str, **data: Any) -> None:
        """Write all fields of a completion. A field that the call leaves out goes."""
        task = self._task(task_id)
        entry = self._find(task, ts)
        if entry is None:
            raise Refused(f"no completion at {ts!r}")
        if not self._is_usage(task):
            kept = entry.get("reading")
            if data.get("reading") not in (None, kept):
                raise Refused("reading is only valid for a sensor task")
            data = {k: v for k, v in data.items() if k != "reading"}
            metadata = self._metadata(task, data)
            if kept is not None:
                metadata["reading"] = kept
        else:
            metadata = self._metadata(task, data)
        for key in METADATA:
            entry.pop(key, None)
        entry.update(metadata)
        if (
            self._is_usage(task)
            and "reading" in entry
            and self._latest_decision(task) == instant(ts)
        ):
            task["sensor"]["baseline"] = entry["reading"]
        self._event("task_completion_updated", task, ts=ts)

    def tick(self) -> None:
        """The watcher of the sensor tasks: 1 pass."""
        for task in self.tasks.values():
            if not (self._is_usage(task) and task["enabled"]):
                continue
            sensor = task["sensor"]
            reading = self.read(sensor["entity_id"], sensor.get("attribute"))
            if sensor.get("baseline") is None and reading is not None:
                sensor["baseline"] = reading
                continue
            if task["next_due"] is not None:
                continue
            base = self._latest_decision(task) or instant(task["created"])
            every = sensor.get("also_every")
            is_late = every and self.now() >= add_months(base, every["interval"])
            is_used = (
                reading is not None and reading - sensor["baseline"] >= sensor["target"]
            )
            if is_late or is_used:
                task["next_due"] = self.now().isoformat()

    # ── Appliances ───────────────────────────────────────────────────────────

    def add_asset(self, data: dict[str, Any]) -> dict[str, Any]:
        """Make an appliance."""
        asset = {"parts": [], **copy.deepcopy(data), "id": self._id("a")}
        self.assets[asset["id"]] = asset
        return asset

    def update_asset(self, asset_id: str, updates: dict[str, Any]) -> None:
        """Change an appliance. The locked fields stay."""
        asset = self._asset(asset_id)
        locked = (asset.get("managed_by") or {}).get("locked_fields") or []
        asset.update({k: v for k, v in updates.items() if k not in locked})

    def update_managed_asset(self, asset_id: str, name: str) -> None:
        """The owner changes the name of its appliance."""
        self._asset(asset_id)["name"] = name

    def adjust_part_stock(self, asset_id: str, part_id: str, delta: float) -> float:
        """Add *delta* to the stock of a part."""
        part = self.part(asset_id, part_id)
        if part is None:
            raise Refused(f"asset {asset_id!r} has no part {part_id!r}")
        part["stock"] = _rounded(max(0, (part.get("stock") or 0) + delta))
        return float(part["stock"])

    def listing(self) -> list[dict[str, Any]]:
        """The reply of ``list_tasks``."""
        return copy.deepcopy(list(self.tasks.values()))

    def asset_listing(self) -> list[dict[str, Any]]:
        """The reply of ``list_assets``."""
        return copy.deepcopy(list(self.assets.values()))
