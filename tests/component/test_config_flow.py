"""Component tests: the config flow, and the unit of a new car."""

from __future__ import annotations

import pytest
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util.unit_system import METRIC_SYSTEM, US_CUSTOMARY_SYSTEM

from custom_components.car_keeper import const
from custom_components.car_keeper.const import DOMAIN


async def _add(hass):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    return result["result"]


@pytest.mark.parametrize(
    ("units", "unit"), [(METRIC_SYSTEM, "km"), (US_CUSTOMARY_SYSTEM, "mi")]
)
async def test_the_flow_asks_no_question(
    hass, persons, hk_entry, call, units, unit
) -> None:
    """A new car starts with the unit of Home Assistant."""
    hass.config.units = units
    entry = await _add(hass)
    assert entry.title == "Car Keeper"
    assert entry.data == {} and entry.options == {}
    assert not entry.supports_options
    car = (await call("add_car", {"name": "Civic"}))["car"]
    assert car["unit"] == unit


async def test_single_instance(hass, setup_entry) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] in ("already_configured", "single_instance_allowed")


@pytest.mark.parametrize(
    ("stored", "option", "unit"),
    [
        # A new store: the choice of the user wins over the unit system.
        (None, "mi", "mi"),
        # The settings had km at the start, also for a user who chose miles.
        ("km", "mi", "mi"),
        # An admin changed the unit in the tab. The tab had the effect.
        ("mi", "km", "mi"),
        ("mi", "mi", "mi"),
        # An option that is not a unit changes nothing.
        ("km", "ly", "km"),
    ],
)
async def test_the_unit_of_an_older_version_moves_to_the_settings(
    hass, hass_storage, persons, hk_entry, call, stored, option, unit
) -> None:
    from ha_harness import MockConfigEntry

    if stored is not None:
        hass_storage[const.STORAGE_KEY] = {
            "version": const.STORAGE_VERSION,
            "minor_version": const.STORAGE_MINOR_VERSION,
            "key": const.STORAGE_KEY,
            "data": {"settings": {"unit": stored, "templates": {}}},
        }
    entry = MockConfigEntry(
        domain=DOMAIN, options={"unit": option, "other": 1}, unique_id=DOMAIN
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.options == {"other": 1}
    assert (await call("add_car", {"name": "Civic"}))["car"]["unit"] == unit
    # A later change in the tab stays after a reload.
    await call("set_settings", {"unit": "km"})
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert (await call("add_car", {"name": "Golf"}))["car"]["unit"] == "km"


async def _abort_reason(hass) -> tuple[str, dict]:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
    return result["reason"], result.get("description_placeholders") or {}


async def test_abort_when_home_keeper_is_not_set_up(hass, persons) -> None:
    assert await _abort_reason(hass) == ("home_keeper_not_set_up", {})


async def test_abort_when_home_keeper_is_missing(hass, persons, monkeypatch) -> None:
    from homeassistant.loader import IntegrationNotFound

    from custom_components.car_keeper import home_keeper

    async def _not_found(hass, domain):
        raise IntegrationNotFound(domain)

    monkeypatch.setattr(home_keeper, "async_get_integration", _not_found)
    assert await _abort_reason(hass) == (
        "home_keeper_missing",
        {"url": "https://github.com/prestomation/ha-home-keeper#installation"},
    )


async def test_abort_when_home_keeper_is_too_old(
    hass, persons, hk_entry, monkeypatch
) -> None:
    import sys

    # A Home Keeper with no panel_tabs module is too old.
    monkeypatch.setitem(sys.modules, "custom_components.home_keeper.panel_tabs", None)
    assert await _abort_reason(hass) == ("home_keeper_too_old", {"version": "0.35.0"})


async def test_abort_when_the_home_keeper_version_is_too_old(
    hass, persons, hk_entry, monkeypatch
) -> None:
    from homeassistant import loader

    integration = await loader.async_get_integration(hass, "home_keeper")
    monkeypatch.setitem(integration.manifest, "version", "0.35.0b7")
    assert await _abort_reason(hass) == ("home_keeper_too_old", {"version": "0.35.0"})
