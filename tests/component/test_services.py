"""Component tests: every service as an admin and as a user who is not an admin.

Record management is admin-only. Every read, ``set_odometer`` and ``log_service``
are open. A read as a user who is not an admin returns every field.
"""

from __future__ import annotations

import copy

import pytest
from homeassistant.exceptions import ServiceValidationError, Unauthorized

from custom_components.car_keeper.api_surface import SERVICES
from custom_components.car_keeper.services import SERVICE_FIELDS

ADMIN_ONLY = {spec.name for spec in SERVICES if spec.admin_only}


async def _car(call, **data):
    reply = await call(
        "add_car",
        {
            "name": "Civic",
            "vin": "1HGCM82633A004352",
            "plate": "ABC-123",
            "odometer": 20000,
            "fuel": "gasoline",
            **data,
        },
    )
    return reply["car"]


def test_the_gates_are_the_design() -> None:
    assert {
        "add_car",
        "update_car",
        "delete_car",
        "correct_odometer",
        "add_item",
        "update_item",
        "delete_item",
        "apply_templates",
        "update_service",
        "delete_service",
        "set_settings",
        "export_data",
        "import_data",
    } == ADMIN_ONLY


# Valid fields, so the schema passes and the gate decides.
_FIELDS = {
    "add_car": {"name": "x"},
    "update_car": {"car_id": "x"},
    "delete_car": {"car_id": "x"},
    "correct_odometer": {"car_id": "x", "value": 1},
    "add_item": {"car_id": "x", "name": "x"},
    "update_item": {"item_id": "x"},
    "delete_item": {"item_id": "x"},
    "apply_templates": {"car_id": "x", "starter_jobs": []},
    "update_service": {"service_id": "x"},
    "delete_service": {"service_id": "x"},
    "import_data": {"document": {}},
}


@pytest.mark.parametrize("service", sorted(ADMIN_ONLY))
async def test_admin_only_services_refuse_a_user(setup_entry, call, service) -> None:
    with pytest.raises(Unauthorized):
        await call(service, _FIELDS.get(service, {}), as_="user")


# The services that take a car, with valid fields for a car with the job "Oil".
_CAR_CALLS = {
    "update_car": {"notes": "x"},
    "delete_car": {},
    "set_odometer": {"value": 20500},
    "correct_odometer": {"value": 20500},
    "add_item": {"name": "Belt", "interval_months": 12},
    "apply_templates": {"starter_jobs": ["wipers"]},
    "log_service": {"items": [" OIL "], "date": "2026-01-01"},
    "get_car": {},
    "list_items": {},
    "list_services": {},
}


async def _two_cars(call) -> dict[str, dict[str, str]]:
    """2 cars, each with the job "Oil": the ID of the car and of the job."""
    out = {}
    for name in ("Civic", "Model 3"):
        car = await _car(call, name=name, vin=None)
        job = await call(
            "add_item", {"car_id": car["id"], "name": "Oil", "interval_months": 6}
        )
        out[name] = {"car": car["id"], "job": job["item"]["id"]}
    return out


def test_each_service_with_a_car_has_a_case() -> None:
    takes = {name for name, f in SERVICE_FIELDS.items() if "car_id" in map(str, f)}
    assert takes == set(_CAR_CALLS)


@pytest.mark.parametrize("service", sorted(_CAR_CALLS))
async def test_a_service_takes_the_name_of_a_car(setup_entry, call, service) -> None:
    ids = await _two_cars(call)
    before = copy.deepcopy(setup_entry.runtime_data.store.state)
    await call(service, {"car_id": "model 3 ", **_CAR_CALLS[service]})
    after = setup_entry.runtime_data.store.state
    civic = ids["Civic"]
    for part, key in (("cars", "car"), ("items", "job")):
        assert after[part][civic[key]] == before[part][civic[key]]
    assert after["readings"][civic["car"]] == before["readings"][civic["car"]]
    with pytest.raises(ServiceValidationError) as info:
        await call(service, {"car_id": "nope", **_CAR_CALLS[service]})
    assert info.value.translation_key == "car_not_found"


async def test_a_job_name_is_of_the_car_of_the_call(setup_entry, call) -> None:
    ids = await _two_cars(call)
    logged = await call(
        "log_service",
        {"car_id": "Model 3", "items": ["oil"], "date": "2026-01-01"},
        as_="user",
    )
    service = logged["service"]
    assert service["car_id"] == ids["Model 3"]["car"]
    assert service["items"] == [ids["Model 3"]["job"]]
    belt = await call(
        "add_item", {"car_id": "Model 3", "name": "Belt", "interval_months": 9}
    )
    await call("add_item", {"car_id": "Civic", "name": "Belt", "interval_months": 9})
    changed = await call(
        "update_service", {"service_id": service["id"], "items": ["belt", "Oil"]}
    )
    assert changed["service"]["items"] == [belt["item"]["id"], ids["Model 3"]["job"]]


async def test_a_name_of_2_cars_changes_nothing(setup_entry, call) -> None:
    first = await _car(call, vin=None)
    second = await _car(call, vin=None)
    before = copy.deepcopy(setup_entry.runtime_data.store.state)
    with pytest.raises(ServiceValidationError) as info:
        await call("delete_car", {"car_id": "Civic"})
    assert info.value.translation_key == "car_ambiguous"
    assert info.value.translation_placeholders == {
        "name": "Civic",
        "ids": ", ".join(sorted([first["id"], second["id"]])),
    }
    assert setup_entry.runtime_data.store.state == before
    await call("delete_car", {"car_id": first["id"]})


async def test_the_websocket_twin_takes_a_name(setup_entry, call, ws) -> None:
    await _car(call)
    client = await ws("admin")
    await client.send_json_auto_id(
        {"type": "car_keeper/set_odometer", "car_id": "CIVIC", "value": 20700}
    )
    reply = await client.receive_json()
    assert reply["success"], reply
    assert reply["result"]["car"]["odometer"]["value"] == 20700


async def test_a_user_gets_the_gate_before_the_name(setup_entry, call) -> None:
    """A refused caller learns nothing about the names."""
    with pytest.raises(Unauthorized):
        await call("delete_car", {"car_id": "nope"}, as_="user")


async def test_a_starter_date_job_with_no_date_is_left_out(setup_entry, call) -> None:
    """A date of today made each new car overdue the day after."""
    added = await call(
        "add_car",
        {
            "name": "Civic",
            "starter_jobs": ["wipers", "registration", "insurance"],
            "due_dates": {"insurance": "2099-03-01"},
        },
    )
    car_id = added["car"]["id"]
    assert added["left_out"] == ["registration"]
    names = {
        i["template_id"] for i in (await call("get_car", {"car_id": car_id}))["items"]
    }
    assert names == {"wipers", "insurance"}
    more = await call(
        "apply_templates", {"car_id": car_id, "starter_jobs": ["inspection", "coolant"]}
    )
    assert more["left_out"] == ["inspection"]
    assert [i["template_id"] for i in more["items"]] == ["coolant"]


async def test_an_import_with_an_error_writes_nothing(setup_entry, call) -> None:
    car = (await call("add_car", {"name": "Civic", "vin": "VIN1", "plate": "AB"}))[
        "car"
    ]
    before = await call("export_data")
    document = {
        "format": 1,
        "data": {
            "cars": [{"id": car["id"], "make": "Honda"}],
            "items": [{"id": "i", "car_id": car["id"], "interval_distance": "far"}],
        },
    }
    reply = await call("import_data", {"document": document})
    assert reply["ok"] is False
    assert await call("export_data") == before
    del document["data"]["items"]
    assert (await call("import_data", {"document": document}))["ok"] is True
    after = (await call("list_cars"))["cars"][0]
    assert (after["make"], after["vin"], after["plate"]) == ("Honda", "VIN1", "AB")


async def test_add_car_with_starter_jobs(setup_entry, call) -> None:
    car = await _car(
        call,
        starter_jobs=["engine_oil", "insurance"],
        due_dates={"insurance": "2027-03-01"},
        unit="mi",
    )
    assert car["unit"] == "mi" and car["lead_distance"] == 600
    assert car["odometer"]["value"] == 20000.0
    view = await call("get_car", {"car_id": car["id"]})
    names = {i["name"]: i for i in view["items"]}
    assert names["Engine oil and filter"]["interval_distance"] == 9300
    assert names["Insurance"]["due_date"] == "2027-03-01"
    assert [r["value"] for r in view["readings"]] == [20000.0]


async def test_a_user_reads_every_field(setup_entry, call) -> None:
    car = await _car(call)
    item = (
        await call(
            "add_item", {"car_id": car["id"], "name": "Oil", "interval_months": 6}
        )
    )["item"]
    await call(
        "log_service",
        {
            "car_id": car["id"],
            "items": [item["id"]],
            "shop": "Ballard Auto",
            "cost": 84.5,
            "notes": "rotated",
        },
    )
    cars = (await call("list_cars", as_="user"))["cars"]
    assert cars[0]["vin"] == "1HGCM82633A004352" and cars[0]["plate"] == "ABC-123"
    view = await call("get_car", {"car_id": car["id"]}, as_="user")
    assert view["services"][0]["cost"] == 84.5
    assert view["services"][0]["shop"] == "Ballard Auto"
    assert view["services"][0]["notes"] == "rotated"
    assert (await call("list_services", {}, as_="user"))["services"][0]["cost"] == 84.5
    assert (await call("list_items", {"car_id": car["id"]}, as_="user"))["items"][0][
        "due"
    ]


async def test_a_user_sets_the_odometer_and_logs_a_service(setup_entry, call) -> None:
    car = await _car(call)
    item = (
        await call(
            "add_item", {"car_id": car["id"], "name": "Oil", "interval_distance": 10000}
        )
    )["item"]
    reply = await call(
        "set_odometer", {"car_id": car["id"], "value": 21000}, as_="user"
    )
    assert reply["car"]["odometer"]["value"] == 21000.0
    with pytest.raises(ServiceValidationError) as info:
        await call("set_odometer", {"car_id": car["id"], "value": 100}, as_="user")
    assert info.value.translation_key == "odometer_decreased"
    logged = await call(
        "log_service",
        {"car_id": car["id"], "items": [item["id"]], "reading": 21500},
        as_="user",
    )
    assert logged["service"]["items"] == [item["id"]]
    view = await call("get_car", {"car_id": car["id"]})
    assert view["car"]["odometer"]["value"] == 21500.0
    oil = view["items"][0]
    assert oil["last_done"]["reading"] == 21500.0
    assert oil["due"]["distance_limit"] == 31500.0


async def test_correct_odometer(setup_entry, call) -> None:
    car = await _car(call)
    reply = await call(
        "correct_odometer", {"car_id": car["id"], "value": 100, "offset": 5}
    )
    assert reply["car"]["odometer"]["value"] == 100.0
    assert reply["car"]["odometer"]["offset"] == 5.0


async def test_an_offset_alone_keeps_a_newer_reading(hass, setup_entry, call) -> None:
    car = await _car(call)
    await call("set_odometer", {"car_id": car["id"], "value": 23456})
    store = setup_entry.runtime_data.store
    rows = copy.deepcopy(store.state["readings"][car["id"]])
    sent = []
    hass.bus.async_listen("car_keeper_car_updated", lambda e: sent.append(e.data))
    hass.bus.async_listen("car_keeper_odometer_updated", lambda e: sent.append(None))
    for _ in range(2):
        reply = await call("correct_odometer", {"car_id": car["id"], "offset": 5})
        await hass.async_block_till_done()
        assert reply["car"]["odometer"]["value"] == 23456
        assert reply["car"]["odometer"]["offset"] == 5.0
        # The second call changes nothing, so it fires no event.
        assert [e["changed_fields"] for e in sent] == [["odometer"]]
    assert store.state["readings"][car["id"]] == rows


async def test_unit_change_converts_each_value(setup_entry, call) -> None:
    car = await _car(call, odometer=16093.44)
    item = (
        await call(
            "add_item", {"car_id": car["id"], "name": "Oil", "interval_distance": 16000}
        )
    )["item"]
    await call(
        "log_service", {"car_id": car["id"], "items": [item["id"]], "reading": 16093.44}
    )
    await call("update_car", {"car_id": car["id"], "unit": "mi"})
    view = await call("get_car", {"car_id": car["id"]})
    assert view["car"]["unit"] == "mi"
    assert view["car"]["odometer"]["value"] == 10000.0
    assert view["car"]["lead_distance"] == 621
    assert view["items"][0]["interval_distance"] == 9942
    assert view["items"][0]["last_done"]["reading"] == 10000.0
    assert view["services"][0]["reading"] == 10000.0


async def test_items_and_service_records(setup_entry, call) -> None:
    car = await _car(call)
    item = (
        await call(
            "add_item", {"car_id": car["id"], "name": "Oil", "interval_months": 6}
        )
    )["item"]
    updated = await call("update_item", {"item_id": item["id"], "interval_months": 12})
    assert updated["item"]["interval_months"] == 12
    added = await call(
        "apply_templates", {"car_id": car["id"], "starter_jobs": ["wipers"]}
    )
    assert added["items"][0]["template_id"] == "wipers"
    service = (
        await call(
            "log_service",
            {"car_id": car["id"], "items": [item["id"]], "date": "2026-01-01"},
        )
    )["service"]
    changed = await call(
        "update_service",
        {
            "service_id": service["id"],
            "date": "2026-02-01",
            "parts_used": [{"asset_id": "a", "part_id": "p"}],
        },
    )
    assert changed["service"]["date"] == "2026-02-01"
    assert changed["service"]["parts_used"] == [
        {"asset_id": "a", "part_id": "p", "quantity": 1}
    ]
    assert (await call("delete_service", {"service_id": service["id"]})) == {
        "service_id": service["id"]
    }
    view = await call("get_car", {"car_id": car["id"]})
    assert view["items"][0]["last_done"] is None
    assert (await call("delete_item", {"item_id": item["id"]})) == {
        "item_id": item["id"]
    }
    assert (await call("delete_car", {"car_id": car["id"]})) == {"car_id": car["id"]}
    assert (await call("list_cars"))["cars"] == []


async def test_errors_are_localized(setup_entry, call) -> None:
    real = await _car(call)
    for service, data, key in (
        ("get_car", {"car_id": "nope"}, "car_not_found"),
        ("update_item", {"item_id": "nope"}, "item_not_found"),
        ("delete_service", {"service_id": "nope"}, "service_not_found"),
        ("add_car", {"name": " "}, "field_required"),
        ("correct_odometer", {"car_id": real["id"]}, "correction_empty"),
        ("apply_templates", {"car_id": "x", "starter_jobs": []}, "car_not_found"),
        ("set_settings", {"templates": {"nope": {}}}, "template_not_found"),
    ):
        with pytest.raises(ServiceValidationError) as info:
            await call(service, data)
        assert info.value.translation_key == key, service


async def test_export_and_import(setup_entry, call) -> None:
    car = await _car(call)
    await call("add_item", {"car_id": car["id"], "name": "Oil", "interval_months": 6})
    exported = await call("export_data")
    assert exported["format"] == 1 and exported["version"] == "0.1.0b10"
    assert exported["data"]["cars"][0]["vin"] == "1HGCM82633A004352"
    preview = await call("import_data", {"document": exported, "dry_run": True})
    assert preview["ok"] and preview["dry_run"] and preview["records"] == 0
    await call("delete_car", {"car_id": car["id"]})
    preview = await call("import_data", {"document": exported, "dry_run": True})
    assert preview["records"] == 3 and (await call("list_cars"))["cars"] == []
    done = await call("import_data", {"document": exported})
    assert done["counts"]["cars"]["created"] == 1
    assert (await call("list_cars"))["cars"][0]["name"] == "Civic"
    bad = await call("import_data", {"document": {"format": 9, "data": {}}})
    assert not bad["ok"]
    assert bad["problems"][0]["message"].startswith("The export format 9 is newer")


async def test_settings(setup_entry, call) -> None:
    reply = await call("set_settings", {"templates": {"wipers": {"months": 6}}})
    assert reply["settings"]["templates"] == {"wipers": {"months": 6}}


async def test_settings_keep_each_override_that_a_call_leaves_out(
    setup_entry, call
) -> None:
    await call("set_settings", {"templates": {"wipers": {"months": 6, "km": 5000}}})
    await call("set_settings", {"templates": {"coolant": {"enabled": False}}})
    reply = await call("set_settings", {"templates": {"wipers": {"months": 9}}})
    assert reply["settings"]["templates"] == {
        "wipers": {"months": 9, "km": 5000},
        "coolant": {"enabled": False},
    }
    # Null gives the built-in values again.
    reply = await call("set_settings", {"templates": {"wipers": None, "adblue": None}})
    assert reply["settings"]["templates"] == {"coolant": {"enabled": False}}
