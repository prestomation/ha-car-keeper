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
                "i": {"id": "i", "car_id": "a", "template_id": "tyre_rotation"},
                "j": {"id": "j", "car_id": "a", "template_id": "tyre_check"},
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


async def test_a_version_1_2_file_has_no_second_migration(hass, hass_storage) -> None:
    """A current file keeps a template id that merely looks old."""
    hass_storage[const.STORAGE_KEY] = {
        "version": 1,
        "minor_version": 2,
        "key": const.STORAGE_KEY,
        "data": {
            "cars": {"a": {"id": "a", "name": "A"}},
            "items": {"i": {"id": "i", "car_id": "a", "template_id": "tyre_check"}},
        },
    }
    store = CarStore(hass)
    await store.load()
    assert store.state["items"]["i"]["template_id"] == "tyre_check"


async def test_a_file_with_a_damaged_record_gives_a_working_integration(
    hass, hass_storage, persons, hk_entry, call, caplog
) -> None:
    """An import stored such a record, and each read raised ``TypeError`` after that."""
    from ha_harness import MockConfigEntry

    hass_storage[const.STORAGE_KEY] = {
        "version": 1,
        "minor_version": 2,
        "key": const.STORAGE_KEY,
        "data": {
            "cars": {"a": {"id": "a", "name": "Civic", "odometer": {"value": "many"}}},
            "items": {
                "i": {
                    "id": "i",
                    "car_id": "a",
                    "name": "Oil",
                    "interval_distance": "far",
                    "interval_months": 12,
                }
            },
            "services": {"s": {"id": "s", "car_id": "a", "items": ["i"]}},
            "readings": {"a": [{"value": 5}]},
        },
    }
    entry = MockConfigEntry(domain=const.DOMAIN, unique_id=const.DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert [c["id"] for c in (await call("list_cars"))["cars"]] == ["a"]
    assert [s["id"] for s in (await call("list_services"))["services"]] == ["s"]
    detail = await call("get_car", {"car_id": "a"})
    assert detail["items"][0]["interval_months"] == 12
    assert "items.i.interval_distance" in caplog.text
    await call("set_odometer", {"car_id": "a", "value": 100})
    await call("log_service", {"car_id": "a", "items": ["i"], "reading": 100})
