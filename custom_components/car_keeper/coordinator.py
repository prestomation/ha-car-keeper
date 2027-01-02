"""The coordinator: the read path of the entities, and the runtime data of the entry.

Car Keeper has no external data to poll. The store tells the coordinator about
each change, and the coordinator sends the document to its entities. The
coordinator also holds the parts of a loaded entry that the services, the
websocket commands and the syncs use.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from . import projections
from .const import (
    DOMAIN,
    ISSUE_ODOMETER_DECREASED,
    ISSUE_ODOMETER_GONE,
    PANEL_VERSION,
)
from .store import CarStore

if TYPE_CHECKING:
    from .hk_presets import PresetSync
    from .hk_sync import HomeKeeperSync
    from .home_keeper import HomeKeeperLink

_LOGGER = logging.getLogger(__name__)


def odometer_issue_id(car_id: str) -> str:
    """The repair issue id of a car whose sensor reports lower values."""
    return f"{ISSUE_ODOMETER_DECREASED}_{car_id}"


def odometer_gone_issue_id(car_id: str) -> str:
    """The repair issue id of a car whose sensor is gone."""
    return f"{ISSUE_ODOMETER_GONE}_{car_id}"


class CarCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Sends the Car Keeper document to the entities after each change."""

    config_entry: ConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, store: CarStore
    ) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN)
        self.store = store
        # Set by async_setup_entry.
        self.home_keeper: HomeKeeperLink
        self.sync: HomeKeeperSync
        self.presets: PresetSync
        self.tab_registered = False
        self.version = PANEL_VERSION
        self._summaries: dict[str, dict[str, Any]] = {}
        self._summaries_key: tuple[int, str] | None = None

    def car_summary(self, car_id: str, day: str) -> dict[str, Any]:
        """The computed values of 1 car. Each store revision computes them 1 time.

        The entities of 1 car share the result, so a store write does not run the
        evaluation of all jobs for each entity. Callers must not change the result.
        """
        key = (self.store.revision, day)
        if key != self._summaries_key:
            self._summaries = {}
            self._summaries_key = key
        if car_id not in self._summaries:
            self._summaries[car_id] = projections.car_summary(
                self.store.state, car_id, day
            )
        return self._summaries[car_id]

    async def _async_update_data(self) -> dict[str, Any]:
        """Return the document. A local read never fails."""
        return self.store.state

    @callback
    def async_store_changed(self) -> None:
        """Send the changed document to the entities."""
        self.async_set_updated_data(self.store.state)

    @callback
    def raise_odometer_issue(self, car_id: str, value: float) -> None:
        """Ask an admin to look at an odometer sensor that reports lower values."""
        car = self.store.state["cars"].get(car_id)
        if car is None:
            return
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            odometer_issue_id(car_id),
            is_fixable=False,
            is_persistent=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_ODOMETER_DECREASED,
            translation_placeholders={
                "car": car["name"],
                "value": str(value),
                "current": str(car["odometer"].get("value")),
                "unit": car["unit"],
            },
        )

    @callback
    def clear_odometer_issue(self, car_id: str) -> None:
        """Delete the odometer issue of a car."""
        ir.async_delete_issue(self.hass, DOMAIN, odometer_issue_id(car_id))

    @callback
    def raise_odometer_gone_issue(self, car_id: str) -> None:
        """Ask an admin to look at an odometer sensor that reports nothing."""
        car = self.store.state["cars"][car_id]
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            odometer_gone_issue_id(car_id),
            is_fixable=False,
            is_persistent=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_ODOMETER_GONE,
            translation_placeholders={
                "car": car["name"],
                "entity": str(car["odometer"]["entity_id"]),
            },
        )

    @callback
    def clear_odometer_gone_issue(self, car_id: str) -> None:
        """Delete the issue of a sensor that is gone."""
        ir.async_delete_issue(self.hass, DOMAIN, odometer_gone_issue_id(car_id))


def find_coordinator(hass: HomeAssistant) -> CarCoordinator | None:
    """The coordinator of the loaded entry, or None."""
    for entry in hass.config_entries.async_loaded_entries(DOMAIN):
        coordinator = getattr(entry, "runtime_data", None)
        if isinstance(coordinator, CarCoordinator):
            return coordinator
    return None
