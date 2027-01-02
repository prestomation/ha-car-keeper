"""The Car Keeper store: the 1 write path for Car Keeper data.

Every change goes through a method of :class:`CarStore`. Each method checks the
input with the pure core, changes the document, saves it, fires the bus events of
the change and then tells the listeners (the coordinator, the ``subscribe``
command and the syncs). Entities, the tab and the cards read the document and
never write it.

``revision`` goes up by 1 on each change. The ``subscribe`` websocket command
sends it, and the client then reads ``get_state`` again.
"""

from __future__ import annotations

import copy
import logging
import uuid
from collections.abc import Callable, Iterable
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import (
    document,
    events,
    import_export,
    models,
    readings,
    templates,
)
from .const import (
    EVENT_CAR_ADDED,
    EVENT_CAR_UPDATED,
    EVENT_DATA_IMPORTED,
    EVENT_ITEM_ADDED,
    EVENT_ITEM_UPDATED,
    EVENT_ODOMETER_UPDATED,
    EVENT_SETTINGS_UPDATED,
    STORAGE_KEY,
    STORAGE_MINOR_VERSION,
    STORAGE_VERSION,
    UNITS,
)
from .models import CarKeeperError

_LOGGER = logging.getLogger(__name__)

Event = tuple[str, dict[str, Any]]


class _CarStorage(Store[dict[str, Any]]):
    """The storage file, with the migration hook."""

    async def _async_migrate_func(
        self,
        old_major_version: int,
        old_minor_version: int,
        old_data: dict[str, Any],
    ) -> dict[str, Any]:
        """Return the document in the current version.

        Version 1.1 is the first version. ``models.normalize_state`` adds each
        missing section, so a new section needs no migration step. Version 1.2
        changes the British ids (``petrol``, ``tyre_*``, ``gearbox_oil``) to
        American English ids.
        """
        if old_major_version == 1 and old_minor_version < 2:
            old_data = models.migrate_ids(old_data)
        return models.normalize_state(old_data)


def today() -> str:
    """Today in the time zone of Home Assistant, as ``YYYY-MM-DD``."""
    return dt_util.now().date().isoformat()


def now() -> str:
    """The time now, aware, in ISO 8601."""
    return dt_util.now().isoformat()


def new_id() -> str:
    """A new record id."""
    return uuid.uuid4().hex


class CarStore:
    """Loads, saves and changes the Car Keeper document, and fires the events."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._storage = _CarStorage(
            hass, STORAGE_VERSION, STORAGE_KEY, minor_version=STORAGE_MINOR_VERSION
        )
        self.state: dict[str, Any] = models.empty_state()
        self.revision = 0
        self._listeners: list[Callable[[], None]] = []

    async def load(self) -> None:
        """Load the document, or start an empty one.

        Version 0.1.0b2 wrote no reading in ``last_done`` of a service with no reading,
        so its jobs had no distance limit. ``last_done`` follows from the history, so
        the load computes it again.
        """
        self.state = models.normalize_state(await self._storage.async_load())
        for car_id in self.state["cars"]:
            document.refresh_last_done(self.state, car_id)

    @callback
    def async_add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Call *listener* after each change. Return a callable that removes it."""
        self._listeners.append(listener)

        def remove() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return remove

    def _notify_listeners(self) -> None:
        for listener in list(self._listeners):
            try:
                listener()
            except Exception:
                _LOGGER.exception("A Car Keeper store listener failed")

    async def _commit(self, fired: list[Event]) -> None:
        """Save, fire the events and tell the listeners."""
        await self._storage.async_save(self.state)
        self.revision += 1
        for name, data in fired:
            self.hass.bus.async_fire(name, data)
        self._notify_listeners()

    async def _commit_change(self, fired: list[Event] | None) -> None:
        """Commit a change of ``document.py``. None is no change."""
        if fired is not None:
            await self._commit(fired)

    # ── Lookups ──────────────────────────────────────────────────────────────

    def _get(self, section: str, key: str, record_id: str) -> dict[str, Any]:
        record = self.state[section].get(record_id)
        if record is None:
            raise CarKeeperError(f"{key}_not_found", id=record_id)
        return copy.deepcopy(record)

    def car(self, car_id: str) -> dict[str, Any]:
        """The car, or ``car_not_found``."""
        return self._get("cars", "car", car_id)

    def item(self, item_id: str) -> dict[str, Any]:
        """The item, or ``item_not_found``."""
        return self._get("items", "item", item_id)

    def service(self, service_id: str) -> dict[str, Any]:
        """The service record, or ``service_not_found``."""
        return self._get("services", "service", service_id)

    # ── Cars ─────────────────────────────────────────────────────────────────

    async def add_car(
        self,
        data: dict[str, Any],
        *,
        starter: Iterable[str] = (),
        names: dict[str, str] | None = None,
        due_dates: dict[str, str] | None = None,
        origin: str | None = None,
        by: str | None = None,
    ) -> dict[str, Any]:
        """Add a car, its first reading and the selected starter jobs."""
        day, stamp = today(), now()
        car = models.build_car(
            data,
            car_id=new_id(),
            today=day,
            default_unit=self.state["settings"]["unit"],
        )
        source = data.get("odometer_source") or readings.MANUAL
        car["odometer"] = readings.bound(
            car["odometer"], source, data.get("odometer_entity_id")
        )
        plans = []
        if starter:
            plans = templates.items_for(
                list(starter),
                unit=car["unit"],
                overrides=self.state["settings"]["templates"],
                names=names or {},
                due_dates=due_dates,
                today=day,
            )
        fired: list[Event] = [(EVENT_CAR_ADDED, events.car_event_data(car, origin))]
        new_items = []
        for plan in plans:
            item = models.build_item(
                plan["data"],
                item_id=new_id(),
                car=car,
                today=day,
                template_id=plan["template_id"],
            )
            new_items.append(item)
            fired.append((EVENT_ITEM_ADDED, events.item_event_data(item, origin)))
        self.state["cars"][car["id"]] = car
        for item in new_items:
            self.state["items"][item["id"]] = item
        value = car["odometer"]["value"]
        if value is not None:
            first = readings.reading(value, stamp, readings.MANUAL, by)
            self.state["readings"][car["id"]] = [first]
            car["odometer"]["updated"] = stamp
            fired.append(
                (EVENT_ODOMETER_UPDATED, events.odometer_event_data(car, first, origin))
            )
        await self._commit(fired)
        return copy.deepcopy(car)

    async def update_car(
        self, car_id: str, data: dict[str, Any], *, origin: str | None = None
    ) -> dict[str, Any]:
        """Change the fields of a car, its unit or the source of its odometer."""
        car = self.car(car_id)
        new, changed = models.update_car(car, data)
        if "odometer_source" in data or "odometer_entity_id" in data:
            odometer = readings.bound(
                new["odometer"],
                data.get("odometer_source") or new["odometer"]["source"],
                data.get("odometer_entity_id", new["odometer"]["entity_id"]),
            )
            if odometer != new["odometer"]:
                new["odometer"] = odometer
                changed.append("odometer")
        unit = data.get("unit")
        if unit is not None and unit != car["unit"]:
            if unit not in UNITS:
                raise CarKeeperError("invalid_field", field="unit")
            document.change_unit(self.state, new, unit)
            changed.append("unit")
        if not changed:
            return car
        self.state["cars"][car_id] = new
        await self._commit(
            [
                (
                    EVENT_CAR_UPDATED,
                    events.changed_data(
                        events.car_event_data(new, origin), sorted(changed)
                    ),
                )
            ]
        )
        return copy.deepcopy(new)

    async def delete_car(
        self, car_id: str, *, origin: str | None = None
    ) -> dict[str, Any]:
        """Delete a car with its items, service records and readings.

        Each record fires its own event. The parts that the services used do not go back
        in stock, because the car did use them.
        """
        car = self.car(car_id)
        await self._commit(document.delete_car(self.state, car_id, origin=origin))
        return car

    async def set_bookkeeping(
        self, section: str, record_id: str, **values: Any
    ) -> None:
        """Write sync fields, such as a Home Keeper id. It fires no event."""
        record = self.state[section].get(record_id)
        if record is None or all(record.get(k) == v for k, v in values.items()):
            return
        record.update(values)
        await self._commit([])

    # ── The odometer ─────────────────────────────────────────────────────────

    async def _write_reading(
        self, car_id: str, outcome: readings.Outcome, origin: str | None
    ) -> None:
        await self._commit(
            document.write_reading(self.state, car_id, outcome, origin=origin)
        )

    async def set_odometer(
        self,
        car_id: str,
        value: float,
        *,
        by: str | None = None,
        origin: str | None = None,
    ) -> dict[str, Any]:
        """Store a typed reading. A value below the last one fails."""
        car = self.car(car_id)
        outcome = readings.typed(car["odometer"], value, now(), by=by)
        await self._write_reading(car_id, outcome, origin)
        return copy.deepcopy(self.state["cars"][car_id])

    async def correct_odometer(
        self,
        car_id: str,
        value: float,
        *,
        offset: float | None = None,
        by: str | None = None,
        origin: str | None = None,
    ) -> dict[str, Any]:
        """Store an admin correction, also a lower value, and a new offset."""
        car = self.car(car_id)
        outcome = readings.corrected(
            car["odometer"], value, now(), offset=offset, by=by
        )
        await self._write_reading(car_id, outcome, origin)
        return copy.deepcopy(self.state["cars"][car_id])

    async def entity_reading(
        self, car_id: str, raw: Any, raw_unit: str | None
    ) -> readings.Outcome:
        """Store a new state of the odometer sensor of a car.

        The caller shows a repair issue when ``Outcome.issue`` is True.
        """
        car = self.car(car_id)
        outcome = readings.from_entity(
            car["odometer"], raw, raw_unit, car["unit"], now()
        )
        if outcome.reading is None and outcome.odometer == car["odometer"]:
            return outcome
        await self._write_reading(car_id, outcome, None)
        return outcome

    async def sensor_silent(self, car_id: str) -> bool:
        """The odometer sensor of a car has no number. Say if it needs the user."""
        car = self.car(car_id)
        when = now()
        odometer = readings.silent(car["odometer"], when)
        if odometer != car["odometer"]:
            self.state["cars"][car_id] = {**car, "odometer": odometer}
            await self._commit([])
        return readings.is_gone(odometer, when)

    # ── Items ────────────────────────────────────────────────────────────────

    async def add_item(
        self, car_id: str, data: dict[str, Any], *, origin: str | None = None
    ) -> dict[str, Any]:
        """Add a maintenance item to a car."""
        car = self.car(car_id)
        item = models.build_item(data, item_id=new_id(), car=car, today=today())
        self.state["items"][item["id"]] = item
        await self._commit([(EVENT_ITEM_ADDED, events.item_event_data(item, origin))])
        return copy.deepcopy(item)

    async def apply_templates(
        self,
        car_id: str,
        template_ids: list[str],
        *,
        names: dict[str, str],
        due_dates: dict[str, str] | None = None,
        origin: str | None = None,
    ) -> list[dict[str, Any]]:
        """Add the selected starter jobs to a car."""

        car = self.car(car_id)
        day = today()
        plans = templates.items_for(
            template_ids,
            unit=car["unit"],
            overrides=self.state["settings"]["templates"],
            names=names,
            due_dates=due_dates,
            today=day,
        )
        new = [
            models.build_item(
                plan["data"],
                item_id=new_id(),
                car=car,
                today=day,
                template_id=plan["template_id"],
            )
            for plan in plans
        ]
        for item in new:
            self.state["items"][item["id"]] = item
        await self._commit(
            [(EVENT_ITEM_ADDED, events.item_event_data(i, origin)) for i in new]
        )
        return copy.deepcopy(new)

    async def update_item(
        self, item_id: str, data: dict[str, Any], *, origin: str | None = None
    ) -> dict[str, Any]:
        """Change the fields of an item."""
        item = self.item(item_id)
        new, changed = models.update_item(item, data)
        if not changed:
            return item
        self.state["items"][item_id] = new
        document.refresh_last_done(self.state, new["car_id"])
        await self._commit(
            [
                (
                    EVENT_ITEM_UPDATED,
                    events.changed_data(events.item_event_data(new, origin), changed),
                )
            ]
        )
        return copy.deepcopy(new)

    async def delete_item(
        self, item_id: str, *, origin: str | None = None
    ) -> dict[str, Any]:
        """Delete an item. The service records keep their history."""
        item = self.item(item_id)
        await self._commit(document.delete_item(self.state, item_id, origin=origin))
        return item

    # ── Service records ──────────────────────────────────────────────────────

    async def log_service(
        self,
        car_id: str,
        data: dict[str, Any],
        *,
        by: str | None = None,
        origin: str | None = None,
    ) -> dict[str, Any]:
        """Add a service record and mark its jobs done."""
        self.car(car_id)
        service_id = new_id()
        fired = document.log_service(
            self.state,
            car_id,
            data,
            service_id=service_id,
            today=today(),
            now=now(),
            by=by,
            origin=origin,
        )
        # The record can go while the save waits.
        service = self.service(service_id)
        await self._commit(fired)
        return service

    async def update_service(
        self, service_id: str, data: dict[str, Any], *, origin: str | None = None
    ) -> dict[str, Any]:
        """Change a service record. ``last_done`` follows the history."""
        self.service(service_id)
        fired = document.update_service(
            self.state, service_id, data, today=today(), origin=origin
        )
        service = self.service(service_id)
        await self._commit_change(fired)
        return service

    async def delete_service(
        self, service_id: str, *, origin: str | None = None
    ) -> dict[str, Any]:
        """Delete a service record. ``last_done`` follows the history."""
        service = self.service(service_id)
        await self._commit(
            document.delete_service(self.state, service_id, origin=origin)
        )
        return service

    # ── The Home Keeper sync ─────────────────────────────────────────────────

    async def sync_done(self, kind: str, entry: dict[str, Any]) -> None:
        """Remove 1 entry that Home Keeper accepted from the sync queue."""
        queue = self.state["sync"][kind]
        if entry in queue:
            queue.remove(entry)
            await self._commit([])

    async def set_completion(
        self,
        service_id: str,
        item_id: str,
        completion: dict[str, Any],
        *,
        seen: dict[str, Any] | None = None,
    ) -> None:
        """Write the Home Keeper completion of 1 job of a service. No event."""
        document.set_completion(self.state, service_id, item_id, completion, seen=seen)
        await self._commit([])

    async def unlink_task(self, item_id: str) -> None:
        """Forget a Home Keeper task that is gone. The job wants none, so no event."""
        await self.set_bookkeeping("items", item_id, hk_task_id=None)

    async def forget_task(self, item_id: str, *, origin: str | None = None) -> None:
        """The user deleted the Home Keeper task of a job: stop the task."""
        if item_id in self.state["items"]:
            await self._commit(document.forget_task(self.state, item_id, origin=origin))

    async def log_completion(self, item_id: str, data: dict[str, Any]) -> None:
        """A user completed a task in Home Keeper: log a service."""
        await self._commit_change(
            document.log_completion(
                self.state,
                item_id,
                data,
                tz=dt_util.get_default_time_zone(),
                service_id=new_id(),
                today=today(),
                now=now(),
            )
        )

    async def change_completion(
        self, service_id: str, item_id: str, data: dict[str, Any]
    ) -> None:
        """A user moved or edited a completion in Home Keeper: change its service."""
        await self._commit_change(
            document.change_completion(
                self.state,
                service_id,
                item_id,
                data,
                tz=dt_util.get_default_time_zone(),
                today=today(),
            )
        )

    async def remove_completion(self, task_id: str, ts: str) -> None:
        """A completion was undone in Home Keeper: take its job off the service."""
        await self._commit_change(
            document.remove_completion(self.state, task_id, ts, today=today())
        )

    # ── Settings ─────────────────────────────────────────────────────────────

    async def set_settings(
        self, changes: dict[str, Any], *, origin: str | None = None
    ) -> dict[str, Any]:
        """Change the settings. A call that changes no value fires no event."""
        settings = self.state["settings"]
        changed = sorted(k for k, v in changes.items() if settings.get(k) != v)
        if not changed:
            return copy.deepcopy(settings)
        self.state["settings"] = {**settings, **{k: changes[k] for k in changed}}
        await self._commit(
            [(EVENT_SETTINGS_UPDATED, events.settings_event_data(changed, origin))]
        )
        return copy.deepcopy(self.state["settings"])

    # ── The due check ────────────────────────────────────────────────────────

    async def check_due(self, day: str) -> None:
        """Fire ``item_due_soon`` or ``item_overdue`` 1 time for each due point."""
        await self._commit_change(document.check_due(self.state, day))

    # ── Import ───────────────────────────────────────────────────────────────

    async def import_plan(
        self, plan: dict[str, Any], *, origin: str | None = None
    ) -> None:
        """Write a checked import plan (``import_export.plan_import``)."""
        self.state = import_export.apply_plan(self.state, plan)
        for car_id in self.state["cars"]:
            document.refresh_last_done(self.state, car_id)
        await self._commit(
            [
                (
                    EVENT_DATA_IMPORTED,
                    events.data_imported_event_data(plan["report"]["counts"], origin),
                )
            ]
        )
