"""A small fake of Home Keeper for the component tier of Car Keeper.

It has the services that Car Keeper calls, with the names, the fields, the replies and
the events of Home Keeper, and it has ``panel_tabs``, which Car Keeper imports. The
rules are in ``tests/fakes/home_keeper_model.py``: what it refuses, how it counts and
what an edit of a completion does.

The fake is used in place of the real Home Keeper because the real one has its
own storage, frontend, entity platforms and the Babel requirement, and it
reloads its entry on some task changes. That makes each test slower and less
exact about which call Car Keeper made. The Docker tier runs Car Keeper with
the real Home Keeper, so the contract is also checked against the real code.

A test can break the fake: ``fake_data(hass)["fail"]`` holds the services that raise an
error, and ``["hang"]`` the ones that never answer. ``["fail_ours"]`` holds the
services that fail only for a call that the sync makes, which has no user.
"""

from __future__ import annotations

import asyncio
import copy
from typing import Any

from home_keeper_model import HomeKeeperModel, Refused
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util

DOMAIN = "home_keeper"
DATA = "home_keeper_fake"


def fake_data(hass: HomeAssistant) -> dict[str, Any]:
    """The records and the calls of the fake."""
    if DATA not in hass.data:

        def _read(entity_id: str, attribute: str | None) -> float | None:
            state = hass.states.get(entity_id)
            raw = state and (
                state.attributes.get(attribute) if attribute else state.state
            )
            try:
                return float(raw)
            except (TypeError, ValueError):
                return None

        def _fire(event: str, data: dict[str, Any]) -> None:
            hass.bus.async_fire(f"{DOMAIN}_{event}", data)

        model = HomeKeeperModel(dt_util.now, read=_read, fire=_fire)
        hass.data[DATA] = {
            "model": model,
            "tasks": model.tasks,
            "assets": model.assets,
            "companions": {},
            "calls": [],
            "fail": {},
            "fail_ours": set(),
            "hang": set(),
        }
    return hass.data[DATA]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the fake services."""
    data = fake_data(hass)
    model: HomeKeeperModel = data["model"]

    handlers: dict[str, Any] = {
        "add_task": lambda d: {"task_id": model.add_task(d)["id"]},
        "update_task": lambda d: model.update_task(d.pop("task_id"), d),
        "delete_task": lambda d: model.delete_task(**d),
        "complete_task": lambda d: model.complete_task(**d),
        "delete_completion": lambda d: model.delete_completion(**d),
        "move_completion": lambda d: model.move_completion(**d),
        "update_completion": lambda d: model.update_completion(**d),
        "snooze_task": lambda d: model.snooze_task(**d),
        "set_due_today": lambda d: model.set_due_today(**d),
        "set_task_meter": lambda d: model.set_task_meter(**d),
        "set_task_consumable": lambda d: model.set_task_consumable(**d),
        "list_tasks": lambda d: {"tasks": model.listing()},
        "add_asset": lambda d: model.add_asset(d) and None,
        "update_asset": lambda d: model.update_asset(d.pop("asset_id"), d),
        "update_managed_asset": lambda d: model.update_managed_asset(**d),
        "list_assets": lambda d: {"assets": model.asset_listing()},
        "adjust_part_stock": lambda d: {"stock": model.adjust_part_stock(**d)},
        "register_companion": lambda d: data["companions"].update({d["domain"]: d}),
    }
    only = {"list_tasks", "list_assets"}
    optional = {"add_task", "adjust_part_stock"}

    async def _handle(call: ServiceCall) -> Any:
        name = call.service
        if name not in only:
            data["calls"].append((name, copy.deepcopy(dict(call.data))))
        if name in data["hang"]:
            await asyncio.Event().wait()
        if name in data["fail"]:
            raise data["fail"][name]
        if name in data["fail_ours"] and call.context.user_id is None:
            # A refused undo says that the completion is not there. So it fails as a
            # Home Keeper that is not loaded.
            if name == "delete_completion":
                raise HomeAssistantError(f"{name} fails")
            raise ServiceValidationError(f"{name} fails")
        # As in Home Keeper, the services stay when the entry is not loaded.
        if name != "register_companion" and not (
            hass.config_entries.async_loaded_entries(DOMAIN)
        ):
            raise HomeAssistantError("Home Keeper is not loaded")
        try:
            return handlers[name](copy.deepcopy(dict(call.data)))
        except Refused as err:
            raise ServiceValidationError(str(err)) from err

    for name in handlers:
        hass.services.async_register(
            DOMAIN,
            name,
            _handle,
            supports_response=SupportsResponse.ONLY
            if name in only
            else SupportsResponse.OPTIONAL
            if name in optional
            else SupportsResponse.NONE,
        )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: Any) -> bool:
    """Load the config entry. The services exist without it, as in Home Keeper."""
    hass.bus.async_fire("home_keeper_register_companions")
    return True


async def async_unload_entry(hass: HomeAssistant, entry: Any) -> bool:
    """Unload the config entry."""
    return True
