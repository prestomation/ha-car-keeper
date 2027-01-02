"""The odometer follower: it copies the state of each bound sensor into the store.

A car with an ``entity`` odometer names a sensor. :class:`OdometerFollower` listens
to the state of each of these sensors, and to each store change, which can bind or
unbind a sensor. Each new state goes to ``CarStore.entity_reading``, which applies
``readings.from_entity``. A second lower value shows a repair issue for the car.
An admin correction (``correct_odometer``) deletes the issue.

A sensor that goes away or that has no number changes nothing: the car keeps its
last reading. Each hour, the follower looks for such a sensor. When it is gone for a
long time (``readings.is_gone``), the car gets a repair issue, which goes when the
sensor has a number again. The follower also follows a sensor that gets another
entity ID.
"""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Callable, Iterable
from typing import Any

from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT
from homeassistant.core import (
    Event,
    EventStateChangedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_interval,
)

from . import readings
from .const import DUE_CHECK_INTERVAL_S
from .coordinator import CarCoordinator
from .history import moment

_LOGGER = logging.getLogger(__name__)


class OdometerFollower:
    """Follows the odometer sensor of each bound car."""

    def __init__(self, hass: HomeAssistant, coordinator: CarCoordinator) -> None:
        self._hass = hass
        self._coordinator = coordinator
        self._bound: dict[str, str] = {}
        #: The time of the odometer of each bound car.
        self._updated: dict[str, str | None] = {}
        self._unsub_states: Callable[[], None] | None = None
        self._unsub_store: Callable[[], None] | None = None
        self._unsubs: list[Callable[[], None]] = []
        #: The cars with the issue of a sensor that reports lower values.
        self._lower: set[str] = set()

    def _wanted(self) -> dict[str, str]:
        """The bound sensor of each car, by car id."""
        out = {}
        for car_id, car in self._coordinator.store.state["cars"].items():
            odometer = car.get("odometer") or {}
            if odometer.get("source") == "entity" and odometer.get("entity_id"):
                out[car_id] = str(odometer["entity_id"])
        return out

    @callback
    def async_start(self) -> None:
        """Listen, and read each bound sensor 1 time now."""
        self._unsub_store = self._coordinator.store.async_add_listener(self._rebind)
        self._unsubs = [
            self._hass.bus.async_listen(
                er.EVENT_ENTITY_REGISTRY_UPDATED, self._registry_changed
            ),
            async_track_time_interval(
                self._hass,
                self._check_gone,
                dt.timedelta(seconds=DUE_CHECK_INTERVAL_S),
                cancel_on_shutdown=True,
            ),
        ]
        self._rebind()
        for car_id, entity_id in self._bound.items():
            self._read(car_id, entity_id)

    @callback
    def async_stop(self) -> None:
        """Stop listening."""
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        for car_id in self._bound:
            self._coordinator.clear_odometer_gone_issue(car_id)
        self._clear_lower(self._lower)
        if self._unsub_store is not None:
            self._unsub_store()
            self._unsub_store = None
        if self._unsub_states is not None:
            self._unsub_states()
            self._unsub_states = None

    @callback
    def _clear_lower(self, car_ids: Iterable[str]) -> None:
        for car_id in list(car_ids):
            self._coordinator.clear_odometer_issue(car_id)
            self._lower.discard(car_id)

    @callback
    def _rebind(self) -> None:
        cars = self._coordinator.store.state["cars"]
        # A correction, a new source, a higher reading and a delete end the problem.
        self._clear_lower(
            c
            for c in self._lower
            if c not in cars or cars[c]["odometer"].get("lower") is None
        )
        wanted = self._wanted()
        updated = {c: cars[c]["odometer"].get("updated") for c in wanted}
        # A corrected service can take the odometer back to an old reading. The sensor
        # can have a newer value that was too low before.
        for car_id, last in self._updated.items():
            if (
                last
                and wanted.get(car_id)
                and wanted[car_id] == self._bound.get(car_id)
            ):
                now = updated[car_id]
                if not now or moment(now) < moment(last):
                    self._read(car_id, wanted[car_id])
        self._updated = updated
        if wanted == self._bound:
            return
        new = {c: e for c, e in wanted.items() if self._bound.get(c) != e}
        for car_id in self._bound:
            if wanted.get(car_id) != self._bound[car_id]:
                self._coordinator.clear_odometer_gone_issue(car_id)
        self._bound = wanted
        if self._unsub_states is not None:
            self._unsub_states()
            self._unsub_states = None
        if wanted:
            self._unsub_states = async_track_state_change_event(
                self._hass, sorted(set(wanted.values())), self._changed
            )
        for car_id, entity_id in new.items():
            self._read(car_id, entity_id)

    @callback
    def _read(self, car_id: str, entity_id: str) -> None:
        """Take the value that the sensor has now."""
        state = self._hass.states.get(entity_id)
        if state is not None:
            self._schedule(car_id, state.state, state.attributes)

    @callback
    def _registry_changed(
        self, event: Event[er.EventEntityRegistryUpdatedData]
    ) -> None:
        """Bind a car to the new entity ID of its sensor."""
        old = event.data.get("old_entity_id")
        for car_id, entity_id in self._bound.items():
            if old is not None and entity_id == old:
                self._coordinator.config_entry.async_create_background_task(
                    self._hass,
                    self._follow_rename(car_id, event.data["entity_id"]),
                    "car_keeper odometer rename",
                )

    async def _follow_rename(self, car_id: str, entity_id: str) -> None:
        store = self._coordinator.store
        if car_id in store.state["cars"]:
            await store.update_car(car_id, {"odometer_entity_id": entity_id})

    def _has_number(self, car_id: str, state: State) -> bool:
        """Whether the sensor reports a number that can be an odometer value."""
        car = self._coordinator.store.state["cars"].get(car_id)
        unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
        return car is not None and not readings.is_no_value(
            car["odometer"], state.state, unit, car["unit"]
        )

    async def _check_gone(self, _now: dt.datetime) -> None:
        """Show a repair issue for each sensor that is gone for a long time."""
        for car_id, entity_id in list(self._bound.items()):
            state = self._hass.states.get(entity_id)
            if state is not None and self._has_number(car_id, state):
                self._coordinator.clear_odometer_gone_issue(car_id)
            elif car_id in self._coordinator.store.state["cars"] and (
                await self._coordinator.store.sensor_silent(car_id)
            ):
                self._coordinator.raise_odometer_gone_issue(car_id)

    @callback
    def _changed(self, event: Event[EventStateChangedData]) -> None:
        state = event.data["new_state"]
        if state is None:
            return
        for car_id, entity_id in self._bound.items():
            if entity_id == state.entity_id:
                if self._has_number(car_id, state):
                    self._coordinator.clear_odometer_gone_issue(car_id)
                self._schedule(car_id, state.state, state.attributes)

    @callback
    def _schedule(self, car_id: str, raw: Any, attributes: Any) -> None:
        unit = attributes.get(ATTR_UNIT_OF_MEASUREMENT)
        self._coordinator.config_entry.async_create_background_task(
            self._hass, self._apply(car_id, raw, unit), "car_keeper odometer"
        )

    async def _apply(self, car_id: str, raw: Any, unit: str | None) -> None:
        if car_id not in self._coordinator.store.state["cars"]:
            return
        outcome = await self._coordinator.store.entity_reading(car_id, raw, unit)
        if outcome.issue:
            self._lower.add(car_id)
            self._coordinator.raise_odometer_issue(
                car_id, float(outcome.odometer["lower"])
            )
