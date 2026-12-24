"""Component tests: the sync with Home Keeper (the fake), both ways."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util.unit_system import METRIC_SYSTEM, US_CUSTOMARY_SYSTEM

FAKE = "home_keeper_fake"


def _fake(hass: HomeAssistant) -> dict[str, Any]:
    return hass.data[FAKE]


def _calls(hass: HomeAssistant, name: str) -> list[dict[str, Any]]:
    return [data for call, data in _fake(hass)["calls"] if call == name]


async def _settle(hass: HomeAssistant) -> None:
    for _ in range(3):
        await hass.async_block_till_done(wait_background_tasks=True)


async def _car_with_job(hass, call, **item) -> tuple[dict, dict]:
    car = (
        await call(
            "add_car",
            {"name": "Civic", "make": "Honda", "odometer": 20000, "vin": "VIN7"},
        )
    )["car"]
    job = (
        await call(
            "add_item",
            {
                "car_id": car["id"],
                "name": "Oil",
                "interval_distance": 15000,
                "interval_months": 12,
                **item,
            },
        )
    )["item"]
    await _settle(hass)
    return car, job


def _store(entry):
    return entry.runtime_data.store


async def test_a_car_is_an_appliance_and_a_job_is_a_task(
    hass, setup_entry, call
) -> None:
    car, job = await _car_with_job(hass, call)
    store = _store(setup_entry)
    (asset,) = _fake(hass)["assets"].values()
    assert asset["name"] == "Civic" and asset["manufacturer"] == "Honda"
    assert "VIN7" not in str(asset)
    assert asset["managed_by"]["car_id"] == car["id"]
    assert asset["managed_by"]["config_entry_id"] == setup_entry.entry_id
    assert store.state["cars"][car["id"]]["hk_asset_id"] == asset["id"]
    (task,) = _fake(hass)["tasks"].values()
    assert store.state["items"][job["id"]]["hk_task_id"] == task["id"]
    assert task["recurrence_type"] == "sensor"
    assert task["sensor"]["entity_id"].startswith("sensor.")
    assert task["sensor"]["target"] == 15000.0
    assert task["sensor"]["baseline"] == 20000.0
    assert task["sensor"]["also_every"] == {"interval": 12, "unit": "months"}
    assert task["source"]["car_keeper"]["item_id"] == job["id"]
    assert task["device_id"] == asset["device_id"] is not None
    passes = setup_entry.runtime_data.sync.passes
    await setup_entry.runtime_data.sync.async_pass()
    assert len(_calls(hass, "add_task")) == 1
    assert setup_entry.runtime_data.sync.passes == passes + 1


async def test_a_service_completes_the_task_and_a_delete_undoes_it(
    hass, setup_entry, call
) -> None:
    car, job = await _car_with_job(hass, call)
    service = (
        await call(
            "log_service",
            {"car_id": car["id"], "items": [job["id"]], "reading": 21000, "cost": 55},
            as_="user",
        )
    )["service"]
    await _settle(hass)
    (complete,) = _calls(hass, "complete_task")
    assert complete["origin"] == "car_keeper"
    assert complete["cost"] == 55 and complete["reading"] == 21000
    stored = _store(setup_entry).state["services"][service["id"]]
    (done,) = stored["hk_completions"].values()
    task = next(iter(_fake(hass)["tasks"].values()))
    assert [c["ts"] for c in task["completions"]] == [done["ts"]]
    assert len(_store(setup_entry).state["services"]) == 1
    await call("delete_service", {"service_id": service["id"]})
    await _settle(hass)
    assert task["completions"] == []
    assert _store(setup_entry).state["sync"]["undo"] == []


async def test_a_completion_in_home_keeper_logs_a_service(
    hass, setup_entry, call
) -> None:
    _car, job = await _car_with_job(hass, call)
    task_id = _store(setup_entry).state["items"][job["id"]]["hk_task_id"]
    await hass.services.async_call(
        "home_keeper",
        "complete_task",
        {
            "task_id": task_id,
            "completed_at": "2026-10-01T10:00:00+00:00",
            "reading": 23000,
            "cost": 40,
        },
        blocking=True,
    )
    await _settle(hass)
    (service,) = _store(setup_entry).state["services"].values()
    assert service["origin"] == "home_keeper"
    assert service["items"] == [job["id"]]
    assert service["date"] == "2026-10-01"
    assert service["reading"] == 23000 and service["cost"] == 40
    assert len(_calls(hass, "complete_task")) == 1
    await hass.services.async_call(
        "home_keeper",
        "delete_completion",
        {"task_id": task_id, "ts": "2026-10-01T10:00:00+00:00"},
        blocking=True,
    )
    await _settle(hass)
    assert _store(setup_entry).state["services"] == {}
    assert _store(setup_entry).state["sync"]["undo"] == []


async def test_a_task_deleted_in_home_keeper_stops_the_task(
    hass, setup_entry, call
) -> None:
    _car, job = await _car_with_job(hass, call)
    task_id = _store(setup_entry).state["items"][job["id"]]["hk_task_id"]
    await hass.services.async_call(
        "home_keeper", "delete_task", {"task_id": task_id}, blocking=True
    )
    await _settle(hass)
    item = _store(setup_entry).state["items"][job["id"]]
    assert item["add_task"] is False and item["hk_task_id"] is None
    assert _fake(hass)["tasks"] == {}


async def test_changes_follow_and_a_deleted_car_releases_its_appliance(
    hass, setup_entry, call
) -> None:
    car, job = await _car_with_job(hass, call)
    await call("update_car", {"car_id": car["id"], "name": "Civic 2", "model": "Si"})
    await call("update_item", {"item_id": job["id"], "interval_distance": 10000})
    await _settle(hass)
    (asset,) = _fake(hass)["assets"].values()
    assert asset["name"] == "Civic 2" and asset["model"] == "Si"
    assert _calls(hass, "update_managed_asset")[-1]["name"] == "Civic 2"
    (task,) = _fake(hass)["tasks"].values()
    assert task["sensor"]["target"] == 10000.0
    await call("correct_odometer", {"car_id": car["id"], "value": 19000})
    await call("update_item", {"item_id": job["id"], "add_task": False})
    await _settle(hass)
    assert _fake(hass)["tasks"] == {}
    assert _calls(hass, "delete_task")[-1]["force"] is True
    await call("delete_car", {"car_id": car["id"]})
    await _settle(hass)
    assert asset["managed_by"] is None


async def test_parts_and_stock(hass, setup_entry, call) -> None:
    car, job = await _car_with_job(hass, call)
    (asset,) = _fake(hass)["assets"].values()
    asset["parts"] = [{"id": "filter", "stock": 3}, {"id": "oil", "stock": 10}]
    link = [{"asset_id": asset["id"], "part_id": "filter", "quantity": 1}]
    await call("update_item", {"item_id": job["id"], "parts": link})
    await _settle(hass)
    (task,) = _fake(hass)["tasks"].values()
    assert task["source"]["parts"] == link
    used = [{"asset_id": asset["id"], "part_id": "oil", "quantity": 4}]
    service = (
        await call(
            "log_service",
            {"car_id": car["id"], "items": [job["id"]], "parts_used": used},
        )
    )["service"]
    await _settle(hass)
    assert asset["parts"][1]["stock"] == 6
    await call("update_service", {"service_id": service["id"], "parts_used": []})
    await _settle(hass)
    assert asset["parts"][1]["stock"] == 10
    bad = [{"asset_id": asset["id"], "part_id": "gone", "quantity": 1}]
    await call("update_service", {"service_id": service["id"], "parts_used": bad})
    await _settle(hass)
    assert _store(setup_entry).state["sync"]["stock"] == []


async def test_removing_car_keeper_releases_the_appliances(
    hass, setup_entry, call
) -> None:
    await _car_with_job(hass, call)
    (asset,) = _fake(hass)["assets"].values()
    await hass.config_entries.async_remove(setup_entry.entry_id)
    await _settle(hass)
    assert asset["managed_by"] is None


# The unit system of the home, the unit of the car, and the state that Home Assistant
# gives an odometer of 30000 there.
OTHER_UNIT = (
    pytest.param(METRIC_SYSTEM, "mi", 48280.32, id="miles in a metric home"),
    pytest.param(US_CUSTOMARY_SYSTEM, "km", 18641.13576712, id="km in a US home"),
)


def _home_keeper_reads(hass: HomeAssistant, sensor: dict[str, Any]) -> float:
    """The value that Home Keeper reads for a binding (``sensor_watcher``)."""
    state = hass.states.get(sensor["entity_id"])
    attribute = sensor.get("attribute")
    return float(state.attributes[attribute] if attribute else state.state)


async def _far_car(hass, call, unit: str) -> tuple[dict, dict, dict]:
    """A car at 30000 with a job each 10000. The car, the job and the task."""
    car = (await call("add_car", {"name": "Far", "odometer": 30000, "unit": unit}))[
        "car"
    ]
    fields = {"car_id": car["id"], "name": "Oil", "interval_distance": 10000}
    job = (await call("add_item", fields))["item"]
    await _settle(hass)
    (task,) = _fake(hass)["tasks"].values()
    return car, job, task


@pytest.mark.parametrize(("units", "unit", "shown"), OTHER_UNIT)
async def test_home_keeper_reads_the_unit_of_the_car(
    hass, setup_entry, call, units, unit, shown
) -> None:
    hass.config.units = units
    car, _job, task = await _far_car(hass, call, unit)
    state = hass.states.get(task["sensor"]["entity_id"])
    assert float(state.state) == pytest.approx(shown)
    assert _home_keeper_reads(hass, task["sensor"]) == task["sensor"]["baseline"]
    await call("set_odometer", {"car_id": car["id"], "value": 31000})
    await _settle(hass)
    read = _home_keeper_reads(hass, task["sensor"])
    assert read - task["sensor"]["baseline"] == 1000


@pytest.mark.parametrize(("units", "unit", "shown"), OTHER_UNIT)
async def test_a_task_of_an_old_version_is_corrected(
    hass, setup_entry, call, units, unit, shown
) -> None:
    hass.config.units = units
    _car, job, task = await _far_car(hass, call, unit)
    # The old version bound the state. Home Keeper took the converted state as the
    # start of the meter, or opened the task too early.
    task["sensor"].pop("attribute", None)
    due_early = shown - 30000 >= 10000
    task["sensor"]["baseline"] = 30000 if due_early else shown
    task["next_due"] = "2026-12-01T08:00:00+00:00" if due_early else None
    await setup_entry.runtime_data.sync.async_pass()
    assert task["sensor"]["attribute"] == "reading"
    assert task["sensor"]["baseline"] == 30000
    assert task["recurrence_type"] == "sensor" and task["next_due"] is None
    assert task["completions"] == [] and _calls(hass, "complete_task") == []
    assert _store(setup_entry).state["items"][job["id"]]["hk_task_id"] == task["id"]


async def test_a_task_that_is_due_stays_due(hass, setup_entry, call) -> None:
    hass.config.units = METRIC_SYSTEM
    car, _job, task = await _far_car(hass, call, "mi")
    await call("set_odometer", {"car_id": car["id"], "value": 41000})
    await _settle(hass)
    task["sensor"].pop("attribute", None)
    task["next_due"] = "2026-12-01T08:00:00+00:00"
    await setup_entry.runtime_data.sync.async_pass()
    assert task["sensor"]["attribute"] == "reading"
    assert task["next_due"] == "2026-12-01T08:00:00+00:00"
