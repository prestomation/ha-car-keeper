"""Docker integration: the sync with the real Home Keeper, both ways.

A car becomes a managed appliance and a job becomes a managed task. A service in
Car Keeper completes the task, a delete undoes it, and a completion in Home Keeper
logs a service in Car Keeper. The test cleans up after itself, so the other tests
of this tier see no extra records.
"""

from __future__ import annotations

import datetime as dt
import time
from typing import Any

CK = "car_keeper"
HK = "home_keeper"


def _call(api, domain: str, service: str, data: dict | None = None) -> Any:
    """Call a service. A reply that Home Keeper is reloading is tried again."""
    deadline = time.monotonic() + 30
    while True:
        resp = api.post(
            f"/api/services/{domain}/{service}?return_response", json=data or {}
        )
        if resp.status_code == 400 and "return_response" in resp.text:
            resp = api.post(f"/api/services/{domain}/{service}", json=data or {})
        if "isn't loaded" not in resp.text or time.monotonic() > deadline:
            break
        time.sleep(0.5)
    assert resp.status_code == 200, (service, resp.status_code, resp.text)
    body = resp.json()
    return body.get("service_response") if isinstance(body, dict) else body


def _wait(check, timeout: float = 15) -> Any:
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = check()
        if last:
            return last
        time.sleep(0.5)
    raise AssertionError(f"timed out, last value: {last!r}")


def _home_keeper_loaded(api) -> bool:
    """Home Keeper reloads its entry after some task changes. Wait for the end."""
    entries = api.get("/api/config/config_entries/entry").json()
    return any(e["domain"] == HK and e["state"] == "loaded" for e in entries)


def _ours(api, kind: str, car_id: str) -> list[dict]:
    rows = _call(api, HK, f"list_{kind}")[kind]
    if kind == "assets":
        return [a for a in rows if (a.get("managed_by") or {}).get("car_id") == car_id]
    return [
        t
        for t in rows
        if ((t.get("source") or {}).get(CK) or {}).get("car_id") == car_id
    ]


def _delete_released(api, car_id: str, asset_id: str) -> None:
    """Delete the appliance of a deleted car, and wait until Home Keeper is quiet."""
    _wait(lambda: _ours(api, "tasks", car_id) == [])
    _wait(
        lambda: [
            a
            for a in _call(api, HK, "list_assets")["assets"]
            if a["id"] == asset_id and a.get("managed_by") is None
        ]
    )
    _call(api, HK, "delete_asset", {"asset_id": asset_id})
    _wait(lambda: _home_keeper_loaded(api), timeout=60)


def test_the_sync_with_the_real_home_keeper(api):
    _wait(lambda: _home_keeper_loaded(api), timeout=60)
    car = _call(
        api, CK, "add_car", {"name": "Sync car", "odometer": 30000, "vin": "SYNCVIN"}
    )["car"]
    car_id = car["id"]
    try:
        job = _call(
            api,
            CK,
            "add_item",
            {
                "car_id": car_id,
                "name": "Sync oil",
                "interval_distance": 10000,
                "interval_months": 12,
            },
        )["item"]
        _call(
            api,
            CK,
            "add_item",
            {"car_id": car_id, "name": "Sync wipers", "interval_months": 12},
        )
        _call(
            api,
            CK,
            "add_item",
            {
                "car_id": car_id,
                "name": "Sync plates",
                "kind": "date",
                "due_date": "2099-03-01",
            },
        )
        (asset,) = _wait(lambda: _ours(api, "assets", car_id))
        assert asset["name"] == "Sync car" and "SYNCVIN" not in str(asset)
        tasks = _wait(
            lambda: (rows := _ours(api, "tasks", car_id)) and len(rows) == 3 and rows
        )
        by_name = {t["name"]: t for t in tasks}
        oil = by_name["Sync oil"]
        assert oil["recurrence_type"] == "sensor"
        assert oil["sensor"]["mode"] == "usage"
        assert oil["sensor"]["target"] == 10000
        # The home is imperial and the car is in km, so the state is in miles.
        assert oil["sensor"]["attribute"] == "reading"
        assert oil["sensor"]["baseline"] == 30000
        assert oil["sensor"]["also_every"]["unit"] == "months"
        # Nobody did the job yet, so Home Keeper does not say that it was done.
        assert not oil.get("completions")
        assert by_name["Sync wipers"]["recurrence_type"] == "floating"
        assert by_name["Sync plates"]["recurrence_type"] == "one-off"
        assert oil["managed_by"]["integration"] == CK

        service = _call(
            api,
            CK,
            "log_service",
            {"car_id": car_id, "items": [job["id"]], "reading": 31000, "cost": 20},
        )["service"]

        def _completions() -> list[dict]:
            task = next(t for t in _ours(api, "tasks", car_id) if t["id"] == oil["id"])
            return task.get("completions") or []

        (done,) = _wait(_completions)
        assert done.get("reading") == 31000 and done.get("cost") == 20
        _wait(
            lambda: _call(api, CK, "get_car", {"car_id": car_id})["services"][0][
                "hk_completions"
            ]
        )
        _call(api, CK, "delete_service", {"service_id": service["id"]})
        _wait(lambda: _completions() == [])

        _call(
            api,
            HK,
            "complete_task",
            {"task_id": oil["id"], "reading": 32000, "cost": 15},
        )
        logged = _wait(
            lambda: _call(api, CK, "get_car", {"car_id": car_id})["services"]
        )
        assert logged[0]["origin"] == "home_keeper"
        assert logged[0]["reading"] == 32000 and logged[0]["items"] == [job["id"]]
        time.sleep(2)
        assert len(_completions()) == 1
    finally:
        _call(api, CK, "delete_car", {"car_id": car_id})
    _delete_released(api, car_id, asset["id"])


def test_a_task_that_an_old_version_opened_too_early(api):
    """Version 0.1.0b1 bound the state, which is in miles in this imperial home."""
    _wait(lambda: _home_keeper_loaded(api), timeout=60)
    car = _call(api, CK, "add_car", {"name": "Old car", "odometer": 30000})["car"]
    car_id = car["id"]

    def _task() -> dict:
        rows = _ours(api, "tasks", car_id)
        return rows[0] if rows else {}

    try:
        _call(
            api,
            CK,
            "add_item",
            {"car_id": car_id, "name": "Old oil", "interval_distance": 10000},
        )
        task = _wait(_task)
        time.sleep(2)
        old = {k: v for k, v in task["sensor"].items() if k != "attribute"}
        # The state is 18641 mi, so a start of 5000 opens the task.
        _call(
            api,
            HK,
            "update_task",
            {"task_id": task["id"], "sensor": {**old, "baseline": 5000}},
        )
        _wait(lambda: _task().get("next_due"), timeout=30)
        _call(api, CK, "set_odometer", {"car_id": car_id, "value": 30001})
        _wait(lambda: (_task().get("sensor") or {}).get("attribute"))
        time.sleep(2)
        fixed = _task()
        assert fixed["id"] == task["id"] and fixed["recurrence_type"] == "sensor"
        assert fixed["sensor"]["baseline"] == 30000
        assert fixed["next_due"] is None
        assert not fixed.get("completions")
        # A correction that stopped after its first update leaves this type.
        _call(
            api,
            HK,
            "update_task",
            {"task_id": task["id"], "recurrence_type": "use"},
        )
        assert _task()["recurrence_type"] == "use"
        _call(api, CK, "set_odometer", {"car_id": car_id, "value": 30002})
        _wait(lambda: (_task().get("sensor") or {}).get("baseline") == 30000)
        assert _task()["recurrence_type"] == "sensor" and _task()["next_due"] is None
        # A job that is due by its distance opens again.
        _call(api, CK, "set_odometer", {"car_id": car_id, "value": 40000})
        _wait(lambda: _task().get("next_due"), timeout=30)
    finally:
        (asset,) = _ours(api, "assets", car_id)
        _call(api, CK, "delete_car", {"car_id": car_id})
    _delete_released(api, car_id, asset["id"])


def test_the_real_home_keeper_follows_each_change(api):
    """The rules that the model in ``tests/fakes`` copies, on the real Home Keeper."""
    _wait(lambda: _home_keeper_loaded(api), timeout=60)
    car = _call(api, CK, "add_car", {"name": "Edit car", "odometer": 30000})["car"]
    car_id = car["id"]
    today = dt.date.today()
    soon = (today + dt.timedelta(days=5)).isoformat()

    def _task(name: str) -> dict:
        return next((t for t in _ours(api, "tasks", car_id) if t["name"] == name), {})

    def _services() -> list[dict]:
        return _call(api, CK, "get_car", {"car_id": car_id})["services"]

    def _add(name: str, **fields: Any) -> str:
        data = {"car_id": car_id, "name": name, **fields}
        return _call(api, CK, "add_item", data)["item"]["id"]

    def _log(item_id: str, **fields: Any) -> str:
        data = {"car_id": car_id, "items": [item_id], **fields}
        return _call(api, CK, "log_service", data)["service"]["id"]

    try:
        (asset,) = _wait(lambda: _ours(api, "assets", car_id))
        parts = [{"name": "Filter", "stock": 10}]
        _call(api, HK, "update_asset", {"asset_id": asset["id"], "parts": parts})
        part = _wait(lambda: _ours(api, "assets", car_id)[0].get("parts"))[0]["id"]
        link = {"asset_id": asset["id"], "part_id": part, "quantity": 1}

        def _stock() -> float:
            (row,) = _ours(api, "assets", car_id)
            return next(p["stock"] for p in row["parts"] if p["id"] == part)

        # A date job gets its next reminder after its service.
        plates = _add("Edit plates", kind="date", due_date=soon, interval_months=12)
        _wait(lambda: str(_task("Edit plates").get("next_due"))[:10] == soon)
        _log(plates)
        later = str(today.year + 1)
        _wait(lambda: str(_task("Edit plates").get("next_due"))[:4] >= later)

        # An old service takes no part. A part that is gone does not stop the sync.
        oil = _add(
            "Edit oil", interval_distance=10000, interval_months=12, add_task=False
        )
        _log(oil)
        gone = {**link, "part_id": "gone"}
        change = {"item_id": oil, "add_task": True, "parts": [gone, link]}
        _call(api, CK, "update_item", change)
        _wait(lambda: (_task("Edit oil").get("source") or {}).get("parts"))
        assert len(_task("Edit oil")["completions"]) == 1 and _stock() == 10
        service = _log(oil, reading=30500, cost=20, shop="Garage")
        _wait(lambda: _stock() == 9)

        # Done on a card, then Undo: the task is late again, and the part is back.
        late = _add(
            "Undo belt", interval_months=1, last_date="2026-01-01", parts=[link]
        )

        def _belt() -> tuple[str, int]:
            task = _task("Undo belt")
            return str(task.get("next_due"))[:10], len(task.get("completions") or [])

        _wait(lambda: (_task("Undo belt").get("source") or {}).get("parts"))
        before = _belt()
        done = _log(late)
        _wait(lambda: _belt()[1] == before[1] + 1 and _stock() == 8)
        _call(api, CK, "delete_service", {"service_id": done})
        _wait(lambda: _belt() == before and _stock() == 9)

        # A corrected service changes its completion.
        day = (today - dt.timedelta(days=3)).isoformat()
        fields = {"service_id": service, "date": day, "cost": 25, "reading": 30400}
        _call(api, CK, "update_service", fields)

        def _entry(cost: float) -> dict:
            rows = _task("Edit oil").get("completions") or []
            return next((c for c in rows if c.get("cost") == cost), {})

        _wait(lambda: str(_entry(25).get("ts"))[:10] == day)
        assert _entry(25)["reading"] == 30400 and _stock() == 9

        # A completion that moves in Home Keeper is the same service.
        _wait(lambda: not any("edit" in str(s["hk_completions"]) for s in _services()))
        before = {s["id"] for s in _services()}
        noon = f"{today - dt.timedelta(days=2)}T12:00:00-05:00"
        move = {"old_ts": _entry(25)["ts"], "new_completed_at": noon}
        _call(api, HK, "move_completion", {"task_id": _task("Edit oil")["id"], **move})
        day = noon[:10]
        _wait(lambda: [s for s in _services() if s["date"] == day])
        (moved,) = [s for s in _services() if s["id"] == service]
        assert moved["shop"] == "Garage" and moved["date"] == day
        assert {s["id"] for s in _services()} == before

        # Off and on keeps the task.
        task_id = _task("Edit oil")["id"]
        _call(api, CK, "update_item", {"item_id": oil, "enabled": False})
        _wait(lambda: _task("Edit oil").get("enabled") is False)
        _call(api, CK, "update_item", {"item_id": oil, "enabled": True})
        _wait(lambda: _task("Edit oil").get("enabled") is True)
        assert _task("Edit oil")["id"] == task_id
    finally:
        _call(api, CK, "delete_car", {"car_id": car_id})
    _delete_released(api, car_id, asset["id"])
