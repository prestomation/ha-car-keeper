"""The storage migration from minor version 1 to 2: British ids to American ids."""

from __future__ import annotations

from custom_components.car_keeper import const
from custom_components.car_keeper.store import CarStore


async def test_a_version_1_1_file_loads_with_the_new_ids(hass, hass_storage) -> None:
    hass_storage[const.STORAGE_KEY] = {
        "version": 1,
        "minor_version": 1,
        "key": const.STORAGE_KEY,
        "data": {
            "cars": {"a": {"id": "a", "fuel": "petrol"}},
            "items": {
                "i": {"id": "i", "template_id": "tyre_rotation"},
                "j": {"id": "j", "template_id": "tyre_check"},
            },
            "settings": {"unit": "km", "templates": {"gearbox_oil": {"months": 6}}},
        },
    }
    store = CarStore(hass)
    await store.load()
    assert store.state["cars"]["a"]["fuel"] == "gasoline"
    assert store.state["items"]["i"]["template_id"] == "tire_rotation"
    assert store.state["items"]["j"]["template_id"] == "tire_check"
    assert store.state["settings"]["templates"] == {"transmission_oil": {"months": 6}}


async def test_a_version_1_2_file_is_not_changed(hass, hass_storage) -> None:
    """A current file keeps an id that merely looks old: no second migration."""
    hass_storage[const.STORAGE_KEY] = {
        "version": 1,
        "minor_version": 2,
        "key": const.STORAGE_KEY,
        "data": {"cars": {"a": {"id": "a", "fuel": "petrol"}}},
    }
    store = CarStore(hass)
    await store.load()
    assert store.state["cars"]["a"]["fuel"] == "petrol"
