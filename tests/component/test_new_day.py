"""Component tests: each open view and each entity shows the days of today.

No store write comes at midnight when no job changes its status. The views and the
entities must still hear of the new day.
"""

from __future__ import annotations

import datetime as dt

import pytest
from ha_harness import async_fire_time_changed
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from custom_components.car_keeper.const import DOMAIN, SIGNAL_STORE_CHANGED


@pytest.fixture
async def started(hass, freezer):
    """Home Assistant in Los Angeles on 2 March 2027, 15:10 local time."""
    await hass.config.async_set_time_zone("America/Los_Angeles")
    freezer.move_to("2027-03-02T23:10:00+00:00")


@pytest.fixture
async def view(hass, started, setup_entry, call):
    """A car with a date job in 41 days. The reply gives the messages and the days."""
    car = (await call("add_car", {"name": "Civic"}))["car"]
    await call(
        "add_item",
        {
            "car_id": car["id"],
            "name": "Plates",
            "kind": "date",
            "due_date": "2027-04-12",
        },
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    sent: list[int] = []

    @callback
    def _keep(revision: int) -> None:
        sent.append(revision)

    async_dispatcher_connect(hass, SIGNAL_STORE_CHANGED, _keep)
    entity_id = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{car['id']}_next_due_date"
    )

    def _days() -> int:
        return hass.states.get(entity_id).attributes["days_left"]

    assert _days() == 41
    return sent, _days


async def _to(hass, freezer, text: str) -> None:
    freezer.move_to(text)
    async_fire_time_changed(hass, dt.datetime.fromisoformat(text))
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_local_midnight_sends_the_new_day(
    hass, view, setup_entry, freezer
) -> None:
    sent, days = view
    store = setup_entry.runtime_data.store
    revision = store.revision
    # Midnight in UTC is not midnight here, and the hourly check finds the same day.
    await _to(hass, freezer, "2027-03-03T00:00:01+00:00")
    await _to(hass, freezer, "2027-03-03T07:59:58+00:00")
    assert sent == [] and days() == 41
    await _to(hass, freezer, "2027-03-03T08:00:00+00:00")
    assert sent == [revision] and days() == 40
    assert store.revision == revision, "the new day wrote the store"
    # The hourly check after midnight sends no second message.
    await _to(hass, freezer, "2027-03-03T09:30:00+00:00")
    assert sent == [revision]
    await _to(hass, freezer, "2027-03-04T08:00:00+00:00")
    assert sent == [revision] * 2 and days() == 39


async def test_a_new_time_zone_with_a_new_date_sends_the_new_day(
    hass, view, freezer
) -> None:
    sent, days = view
    # 16:10 on 2 March in Denver: the same date.
    await hass.config.async_update(time_zone="America/Denver")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert sent == [] and days() == 41
    # 08:10 on 3 March in Tokyo.
    await hass.config.async_update(time_zone="Asia/Tokyo")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(sent) == 1 and days() == 40
    # 1 more midnight, in the new time zone.
    await _to(hass, freezer, "2027-03-03T15:00:10+00:00")
    assert len(sent) == 2 and days() == 39


async def test_an_unloaded_entry_sends_no_new_day(
    hass, view, setup_entry, freezer
) -> None:
    sent, _ = view
    assert await hass.config_entries.async_unload(setup_entry.entry_id)
    await _to(hass, freezer, "2027-03-03T08:00:00+00:00")
    assert sent == []
