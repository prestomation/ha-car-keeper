"""Component tests: the rules of the Home Keeper sync, with the real store and events.

Each test has 1 rule that a user can see. ``test_a_random_walk`` mixes them and checks
``tests/fakes/sync_invariants.py``, as the stateful unit test does for the pure plan.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import random
from typing import Any

import home_keeper_model
import pytest
import sync_invariants
from ha_harness import MockConfigEntry, async_fire_time_changed
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Context, Event, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util

from custom_components.car_keeper import (
    hk_sync,
    home_keeper,
    import_export,
    projections,
    task_plan,
)
from custom_components.car_keeper.const import DOMAIN

HK = "home_keeper"


class World:
    """1 car with its appliance, and short names for the calls."""

    def __init__(self, hass: Any, entry: Any, call: Any) -> None:
        self.hass, self.entry, self.call = hass, entry, call
        self.fake = hass.data["home_keeper_fake"]
        self.model = self.fake["model"]
        self.store = entry.runtime_data.store
        self.sync = entry.runtime_data.sync
        self.car_id = ""
        self.events: list[tuple[str, dict[str, Any]]] = []

        @callback
        def _heard(event: Event[Any]) -> None:
            self.events.append((str(event.event_type), dict(event.data)))

        for noun in ("service", "item", "car"):
            for verb in ("added", "updated", "removed", "logged"):
                hass.bus.async_listen(f"car_keeper_{noun}_{verb}", _heard)

    async def settle(self) -> None:
        for _ in range(4):
            await self.hass.async_block_till_done(wait_background_tasks=True)

    async def add_car(self, **data: Any) -> str:
        reply = await self.call("add_car", {"name": "Civic", "odometer": 20000, **data})
        await self.settle()
        return str(reply["car"]["id"])

    async def job(self, **data: Any) -> str:
        fields = {"car_id": self.car_id, "name": "Oil", **data}
        reply = await self.call("add_item", fields)
        await self.settle()
        return str(reply["item"]["id"])

    async def log(self, *items: str, **data: Any) -> str:
        fields = {"car_id": self.car_id, "items": list(items), **data}
        reply = await self.call("log_service", fields)
        await self.settle()
        return str(reply["service"]["id"])

    async def change(self, service: str, **data: Any) -> None:
        await self.call(service, data)
        await self.settle()

    async def hk(self, service: str, **data: Any) -> None:
        """A Home Keeper user does something. The calls of the sync have no user."""
        await self.hass.services.async_call(
            HK, service, data, blocking=True, context=Context(user_id="someone")
        )
        await self.settle()

    def item(self, item_id: str) -> dict[str, Any]:
        return self.store.state["items"][item_id]

    def service(self, service_id: str) -> dict[str, Any]:
        return self.store.state["services"][service_id]

    def task(self, item_id: str) -> dict[str, Any]:
        return self.model.tasks[self.item(item_id)["hk_task_id"]]

    def entry_of(self, service_id: str, item_id: str) -> dict[str, Any]:
        """The Home Keeper completion of a service."""
        ts = self.service(service_id)["hk_completions"][item_id]["ts"]
        return next(c for c in self.task(item_id)["completions"] if c["ts"] == ts)

    def calls(self, name: str) -> list[dict[str, Any]]:
        return [data for call, data in self.fake["calls"] if call == name]

    def add_part(self, part_id: str = "filter", stock: int = 10) -> dict[str, Any]:
        """A part of the appliance, as the link of a job."""
        asset_id = self.store.state["cars"][self.car_id]["hk_asset_id"]
        self.model.assets[asset_id]["parts"].append({"id": part_id, "stock": stock})
        return {"asset_id": asset_id, "part_id": part_id, "quantity": 1}

    def knew(self, days: int, value: float) -> None:
        """The car had a reading some days ago."""
        when = (dt_util.now() + dt.timedelta(days=days)).isoformat()
        rows = self.store.state["readings"][self.car_id]
        rows.insert(0, {"ts": when, "value": value, "source": "manual", "by": None})

    def completed_events(self) -> list[dict[str, Any]]:
        """Collect the Home Keeper events that an automation of a user can hear."""
        heard: list[dict[str, Any]] = []
        self.hass.bus.async_listen(
            f"{HK}_task_completed", callback(lambda event: heard.append(event.data))
        )
        return heard

    def due(self, item_id: str) -> dict[str, Any]:
        return projections.evaluate_item(
            self.store.state, self.item(item_id), _day(0), None
        )


@pytest.fixture
async def world(hass, setup_entry, call) -> World:
    out = World(hass, setup_entry, call)
    out.car_id = await out.add_car()
    return out


def _day(days: int) -> str:
    return (dt_util.now().date() + dt.timedelta(days=days)).isoformat()


# ── 1. The reminder of a date job ────────────────────────────────────────────


async def test_a_date_job_has_a_reminder_after_each_service(world) -> None:
    job = await world.job(kind="date", due_date=_day(5), interval_months=12)
    assert world.task(job)["next_due"][:10] == _day(5)
    for _ in range(3):
        # The user logs the service some days before the date.
        await world.log(job)
        limit = world.due(job)["date_limit"]
        task = world.task(job)
        assert limit > _day(5)
        assert task["due"][:10] == task["next_due"][:10] == limit


async def test_a_new_date_task_with_an_older_service_has_a_reminder(world) -> None:
    job = await world.job(
        kind="date", due_date=_day(5), interval_months=12, add_task=False
    )
    await world.log(job)
    await world.change("update_item", item_id=job, add_task=True)
    assert len(world.task(job)["completions"]) == 1
    assert world.task(job)["next_due"][:10] == world.due(job)["date_limit"]


async def test_a_date_task_that_version_0_1_0b2_ended_gets_its_reminder(world) -> None:
    job = await world.job(kind="date", due_date=_day(5), interval_months=12)
    await world.log(job)
    task = world.task(job)
    # The old version sent the new date first, and then completed that date.
    task["next_due"] = None
    await world.sync.async_pass()
    assert task["next_due"][:10] == task["due"][:10] == world.due(job)["date_limit"]


# ── 2. Off and on ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("switch", ["enabled", "add_task"])
async def test_off_and_on_keeps_the_task(world, switch) -> None:
    job = await world.job(interval_months=6)
    task = world.task(job)
    await world.change("update_item", item_id=job, **{switch: False})
    assert task["enabled"] is False and world.item(job)["hk_task_id"] == task["id"]
    await world.change("update_item", item_id=job, **{switch: True})
    assert world.item(job)["add_task"] is True
    assert world.task(job) is task and task["enabled"] is True
    assert world.calls("delete_task") == []


async def test_a_link_to_a_task_that_the_old_version_deleted_goes(world) -> None:
    job = await world.job(interval_months=6)
    await world.change("update_item", item_id=job, enabled=False)
    world.model.tasks.clear()
    await world.sync.async_pass()
    assert world.item(job)["hk_task_id"] is None and world.item(job)["add_task"] is True
    await world.change("update_item", item_id=job, enabled=True)
    assert world.task(job)["enabled"] is True and world.item(job)["add_task"] is True


# ── 3. A service with no reading ─────────────────────────────────────────────


async def test_a_service_with_no_reading_keeps_the_distance_limit(world) -> None:
    job = await world.job(interval_distance=10000)
    await world.change("set_odometer", car_id=world.car_id, value=24000)
    service = await world.log(job)
    assert world.service(service)["reading"] == 24000
    assert world.due(job)["distance_limit"] == 34000
    assert world.task(job)["sensor"]["baseline"] == 24000


async def test_an_old_service_with_no_reading_keeps_the_distance_limit(world) -> None:
    world.knew(-40, 15000)
    job = await world.job(interval_distance=10000)
    await world.change("set_odometer", car_id=world.car_id, value=24000)
    service = await world.log(job, date=_day(-30))
    # The record says what the user typed. The job counts from the best known reading.
    assert world.service(service)["reading"] is None
    assert world.due(job)["distance_limit"] == 25000
    assert world.task(job)["sensor"]["baseline"] == 15000


async def test_a_later_reading_is_no_reading_of_an_old_service(world) -> None:
    job = await world.job(interval_distance=10000, interval_months=12)
    await world.change("set_odometer", car_id=world.car_id, value=50000)
    service = await world.log(job, date=_day(-300))
    due = world.due(job)
    assert due["distance_limit"] is None and due["date_limit"] > _day(0)
    # Home Keeper writes the odometer of now. That is not the reading of the service.
    assert "reading" not in world.entry_of(service, job)
    assert world.service(service)["hk_completions"][job].keys() == {"task_id", "ts"}
    await world.change("update_service", service_id=service, reading=30000)
    assert world.due(job)["distance_limit"] == 40000
    assert world.entry_of(service, job)["reading"] == 30000
    assert world.task(job)["sensor"]["baseline"] == 30000


async def test_a_last_date_with_no_reading_takes_no_later_one(world) -> None:
    job = await world.job(interval_distance=10000, last_date=_day(-300))
    assert world.item(job)["start"] == {
        "date": _day(-300),
        "reading": None,
        "done": True,
    }
    assert "reading" not in world.task(job)["completions"][0]
    world.knew(-310, 12000)
    job = await world.job(interval_distance=10000, last_date=_day(-300))
    assert world.item(job)["start"]["reading"] == 12000
    assert world.task(job)["sensor"]["baseline"] == 12000


async def test_a_limit_that_the_old_version_lost_comes_back(world, hass) -> None:
    world.knew(-40, 15000)
    job = await world.job(interval_distance=10000)
    await world.log(job, date=_day(-30))
    world.item(job)["last_done"]["reading"] = None
    await world.store._storage.async_save(world.store.state)
    await world.store.load()
    assert world.item(job)["last_done"]["reading"] == 15000


# ── 4. A step that fails ─────────────────────────────────────────────────────


async def test_a_part_that_is_gone_does_not_stop_the_other_jobs(world, caplog) -> None:
    gone, good = world.add_part("gone"), world.add_part("good")
    job = await world.job(interval_months=6, parts=[gone, good])
    assert world.task(job)["source"]["parts"] == [gone, good]
    asset = world.model.assets[gone["asset_id"]]
    asset["parts"] = [p for p in asset["parts"] if p["id"] != "gone"]
    await world.change("update_item", item_id=job, parts=[good, gone], name="Oil 2")
    other = await world.job(name="Wipers", interval_months=6)
    assert world.task(other)["name"] == "Wipers"
    assert world.task(job)["name"] == "Oil 2"
    assert world.task(job)["source"]["parts"] == [good]
    assert caplog.text.count("the part gone: it is gone in Home Keeper") == 1


async def test_a_refused_step_is_logged_1_time_and_tried_again(
    world, hass, caplog
) -> None:
    job = await world.job(interval_months=6)
    world.fake["fail"]["update_task"] = ServiceValidationError("no such name")
    await world.change("update_item", item_id=job, name="Oil 2")
    other = await world.job(name="Wipers", interval_months=6)
    assert world.task(other)["name"] == "Wipers" and world.task(job)["name"] == "Oil"
    (line,) = [
        r.getMessage()
        for r in caplog.records
        if r.levelname == "WARNING" and "no such name" in r.getMessage()
    ]
    assert "tasks.updates of Civic / Oil 2" in line
    world.fake["fail"].clear()
    # No change comes. The sync tries again by itself.
    async_fire_time_changed(hass, dt_util.utcnow() + dt.timedelta(hours=2))
    await world.settle()
    assert world.task(job)["name"] == "Oil 2"


async def test_the_time_to_the_next_try_grows_and_starts_again(world) -> None:
    job = await world.job(interval_months=6)
    sync = world.sync
    world.fake["fail"]["update_task"] = HomeAssistantError("down")
    await world.change("update_item", item_id=job, name="Oil 2")
    assert sync._retry is not None
    first = sync._retry_s
    for _ in range(10):
        await sync.async_pass()
    assert first < sync._retry_s == hk_sync.RETRY_MAX_S
    world.fake["fail"].clear()
    await sync.async_pass()
    assert sync._retry is None and sync._retry_s == hk_sync.RETRY_S


async def test_a_call_that_hangs_ends(world, monkeypatch) -> None:
    job = await world.job(interval_months=6)
    monkeypatch.setattr(hk_sync, "CALL_TIMEOUT_S", 0.01)
    world.fake["hang"].add("update_task")
    await world.call("update_item", {"item_id": job, "name": "Oil 2"})
    await world.sync.async_pass()
    assert world.sync._retry is not None
    world.fake["hang"].clear()
    await world.sync.async_pass()
    assert world.task(job)["name"] == "Oil 2"


async def test_an_undo_and_a_stock_move_wait_for_home_keeper(world) -> None:
    job = await world.job(interval_months=6)
    part = world.add_part()
    service = await world.log(job, parts_used=[part])
    entry = world.entry_of(service, job)
    asset = world.model.assets[part["asset_id"]]
    assert asset["parts"][0]["stock"] == 9
    for name in ("delete_completion", "adjust_part_stock"):
        world.fake["fail"][name] = HomeAssistantError("not loaded")
    await world.change("delete_service", service_id=service)
    assert entry in world.task(job)["completions"]
    world.fake["fail"].clear()
    await world.sync.async_pass()
    assert entry not in world.task(job)["completions"]
    assert asset["parts"][0]["stock"] == 10
    assert world.store.state["sync"] == {"undo": [], "stock": []}


async def test_a_stock_move_runs_1_time_after_a_time_limit(world, monkeypatch) -> None:
    """Home Keeper moves the count before it saves, so a second call moves it again."""
    part = world.add_part()
    job = await world.job(interval_months=6)
    monkeypatch.setattr(hk_sync, "CALL_TIMEOUT_S", 0.01)
    world.fake["hang"].add("adjust_part_stock")
    await world.log(job, parts_used=[part])
    world.fake["hang"].clear()
    await world.sync.async_pass()
    assert len(world.calls("adjust_part_stock")) == 1


async def test_a_reload_of_home_keeper_is_no_error(
    world, hass, hk_entry, caplog
) -> None:
    """An older Home Keeper reloads its entry after some changes."""
    job = await world.job(interval_months=6)
    first = await world.log(job)
    # The reload starts, and the link does not know it yet.
    object.__setattr__(hk_entry, "state", ConfigEntryState.UNLOAD_IN_PROGRESS)
    assert world.entry.runtime_data.home_keeper.available
    caplog.clear()
    await world.change("delete_service", service_id=first)
    await world.change("update_item", item_id=job, name="New name")
    assert not [r for r in caplog.records if r.levelname == "WARNING"]
    assert world.store.state["sync"]["undo"]
    object.__setattr__(hk_entry, "state", ConfigEntryState.LOADED)
    async_fire_time_changed(hass, dt_util.utcnow() + dt.timedelta(hours=1))
    await world.settle()
    assert "New name" in world.task(job)["name"]
    assert world.store.state["sync"]["undo"] == []


async def test_a_new_service_never_gets_a_completion_that_goes(world) -> None:
    """The undo of a service fails, and the user logs the service again."""
    job = await world.job(interval_months=6)
    first = await world.log(job, date=_day(-20), notes="Wrong")
    world.fake["fail_ours"] = {"delete_completion"}
    await world.change("delete_service", service_id=first)
    again = await world.log(job, date=_day(-20), notes="Right")
    assert world.calls("update_completion") == []
    world.fake["fail_ours"].clear()
    await world.sync.async_pass()
    assert world.entry_of(again, job)["note"] == "Right"
    notes = [c.get("note") for c in world.task(job)["completions"]]
    assert notes.count("Right") == 1 and "Wrong" not in notes


async def test_a_change_during_a_pass_sends_its_undo_first(world, hass) -> None:
    """The pass plans again only after Home Keeper got the undo of the change."""
    job = await world.job(interval_months=6)
    first = await world.log(job)
    ts = world.entry_of(first, job)["ts"]
    heard: list[str] = []

    @callback
    def _heard(event: Event[Any]) -> None:
        name = event.data["service"]
        if event.data["domain"] != HK:
            return
        heard.append(name)
        if name == "complete_task" and heard.count(name) == 1:
            hass.async_create_task(world.call("delete_service", {"service_id": first}))

    hass.bus.async_listen("call_service", _heard)
    await world.log(job, date=_day(-9))
    assert ts not in [c["ts"] for c in world.task(job)["completions"]]
    after = heard[heard.index("complete_task") + 1 :]
    assert after.index("delete_completion") < after.index("list_tasks")


async def test_a_sync_passes_again_after_a_change_during_a_pass(world) -> None:
    job = await world.job(interval_months=6)
    world.sync.schedule()
    # The pass holds the lock. The change comes in the middle of it.
    await asyncio.sleep(0)
    await world.change("update_item", item_id=job, name="New name")
    assert "New name" in world.task(job)["name"]


# ── 5. Old services and the stock ────────────────────────────────────────────


async def test_old_services_take_no_parts_again(world) -> None:
    part = world.add_part()
    job = await world.job(interval_distance=10000, parts=[part], add_task=False)
    for days in (-200, -100, 0):
        await world.log(job, date=_day(days))
    await world.change("update_item", item_id=job, add_task=True)
    task = world.task(job)
    asset = world.model.assets[part["asset_id"]]
    assert len(task["completions"]) == 3 and task["source"]["parts"] == [part]
    assert asset["parts"][0]["stock"] == 10
    await world.log(job)
    assert asset["parts"][0]["stock"] == 9


async def test_a_task_that_refuses_old_services_still_takes_parts(world) -> None:
    part = world.add_part()
    job = await world.job(interval_months=6, parts=[part], add_task=False)
    await world.log(job, date=_day(-100))
    world.fake["fail_ours"] = {"complete_task"}
    await world.change("update_item", item_id=job, add_task=True)
    other = await world.log(job, date=_day(-50))
    assert world.task(job)["source"]["parts"] == [part]
    await world.hk("complete_task", task_id=world.task(job)["id"])
    assert world.model.assets[part["asset_id"]]["parts"][0]["stock"] == 9
    # The call for the other one did not work yet.
    assert world.service(other)["hk_completions"][job]["open"] is True


async def test_a_new_service_waits_for_the_part_links(world) -> None:
    job = await world.job(interval_months=6)
    part = world.add_part()
    world.fake["fail_ours"] = {"set_task_consumable"}
    await world.change("update_item", item_id=job, parts=[part])
    service = await world.log(job)
    stock = world.model.assets[part["asset_id"]]["parts"][0]
    assert world.task(job)["source"].get("parts") is None
    assert world.calls("complete_task") == [] and stock["stock"] == 10
    world.fake["fail_ours"] = set()
    await world.sync.async_pass()
    assert world.entry_of(service, job)["stock_drawn"] and stock["stock"] == 9


async def test_a_service_does_not_wait_for_refused_part_links_for_ever(
    world, freezer, caplog
) -> None:
    job = await world.job(interval_months=6)
    part = world.add_part()
    world.fake["fail_ours"] = {"set_task_consumable"}
    await world.change("update_item", item_id=job, parts=[part])
    service = await world.log(job)
    text = "Home Keeper does not take the parts of this task"
    for minutes in (30, 29):
        freezer.tick(dt.timedelta(minutes=minutes))
        await world.sync.async_pass()
    assert world.calls("complete_task") == [] and text not in caplog.text
    for _ in range(2):
        freezer.tick(dt.timedelta(minutes=1))
        await world.sync.async_pass()
    assert world.entry_of(service, job) and len(world.calls("complete_task")) == 1
    assert caplog.text.count(text) == 1 and "Civic / Oil" in caplog.text


async def test_a_part_list_that_home_keeper_refuses_is_corrected(world) -> None:
    job = await world.job(interval_months=6)
    part, other = world.add_part(), world.add_part("other")
    parts = [part, {**other, "quantity": 0}, {**part, "quantity": 2}]
    await world.change("update_item", item_id=job, parts=parts)
    assert world.sync._steps.failed == {}
    assert world.task(job)["source"]["parts"] == [{**part, "quantity": 3}]
    service = await world.log(job)
    assert world.entry_of(service, job)["stock_drawn"]
    # Car Keeper keeps the list as the user gave it.
    assert len(world.item(job)["parts"]) == 3
    # Home Keeper stores 3 decimals, and an exact sum of these is 3.3000000000000003.
    parts = [{**part, "quantity": 1.1}, {**part, "quantity": 2.2}]
    await world.change("update_item", item_id=job, parts=parts)
    assert world.task(job)["source"]["parts"] == [{**part, "quantity": 3.3}]
    sent = len(world.calls("set_task_consumable"))
    await world.sync.async_pass()
    assert len(world.calls("set_task_consumable")) == sent


async def test_a_completion_with_no_reply_goes_with_its_service(
    world, monkeypatch
) -> None:
    job = await world.job(interval_months=6, last_date=_day(-90))
    complete = world.model.complete_task

    def _no_reply(**data: Any) -> None:
        complete(**data)
        raise home_keeper_model.Refused("no reply")

    monkeypatch.setattr(world.model, "complete_task", _no_reply)
    service = await world.log(job)
    assert len(world.task(job)["completions"]) == 2
    await world.change("delete_service", service_id=service)
    assert len(world.task(job)["completions"]) == 1


# ── 6. The time limit of a job with a distance ───────────────────────────────


@pytest.mark.parametrize(
    "limits",
    [
        {"interval_distance": 10000, "interval_months": 12},
        {"interval_distance": 10000},
        {"interval_months": 6},
        {"kind": "date", "due_date": "2099-01-01"},
    ],
)
async def test_no_pass_completes_a_job_that_nobody_did(world, limits) -> None:
    heard = world.completed_events()
    job = await world.job(**limits)
    # The start of version 0.1.0b2 does not say if somebody did the job.
    del world.item(job)["start"]["done"]
    if "interval_distance" in limits:
        assert world.task(job)["completions"] == []
    await world.sync.async_pass()
    await world.change("update_item", item_id=job, name="Oil 2")
    later = dt_util.now() + dt.timedelta(days=200)
    world.model.now = lambda: later
    world.model.tick()
    await world.sync.async_pass()
    assert heard == world.calls("complete_task") == []


async def test_a_usage_task_that_nobody_did_counts_from_its_first_day(world) -> None:
    job = await world.job(interval_distance=10000, interval_months=12)
    task = world.task(job)
    for days, is_due in ((360, False), (370, True)):
        later = dt_util.now() + dt.timedelta(days=days)
        world.model.now = lambda when=later: when
        world.model.tick()
        assert (task["next_due"] is not None) is is_due


async def test_a_task_that_becomes_a_time_task_gets_its_date(world) -> None:
    heard = world.completed_events()
    job = await world.job(interval_distance=10000, interval_months=12)
    await world.change("update_item", item_id=job, interval_distance=None)
    task = world.task(job)
    assert task["recurrence_type"] == "floating" and task["completions"] == []
    assert task["next_due"][:10] == world.due(job)["date_limit"]
    await world.change("update_item", item_id=job, interval_months=3)
    assert task["next_due"][:10] == world.due(job)["date_limit"] < _day(100)
    assert heard == []


async def test_a_real_last_service_reaches_home_keeper_1_time(world) -> None:
    job = await world.job(interval_months=12, last_date=_day(-90), add_task=False)
    newer = await world.log(job, date=_day(-20))
    await world.change("update_item", item_id=job, add_task=True)
    await world.change("update_item", item_id=job, name="Oil 2")
    days = sorted(c["ts"][:10] for c in world.task(job)["completions"])
    assert days == [_day(-90), _day(-20)]
    await world.change("delete_service", service_id=newer)
    assert world.task(job)["next_due"][:10] == world.due(job)["date_limit"]


@pytest.mark.parametrize("fields", [{}, {"last_date": "2025-06-01"}])
async def test_a_start_that_a_user_deletes_does_not_come_back(world, fields) -> None:
    job = await world.job(interval_months=6, **fields)
    task = world.task(job)
    (start,) = task["completions"]
    await world.hk("delete_completion", task_id=task["id"], ts=start["ts"])
    await world.change("update_item", item_id=job, name="Oil 2")
    assert task["completions"] == [] and world.store.state["services"] == {}
    limit = world.due(job)["date_limit"]
    assert task["next_due"][:10] == (_day(0) if fields else limit)
    assert world.item(job)["start"]["done"] is False


@pytest.mark.parametrize("edit", [False, True])
async def test_a_start_that_a_user_changes_changes_the_job(world, edit) -> None:
    job = await world.job(interval_months=6)
    task = world.task(job)
    world.events.clear()
    moved = dt_util.now() - dt.timedelta(days=50)
    await world.hk(
        "move_completion",
        task_id=task["id"],
        old_ts=task["completions"][0]["ts"],
        new_completed_at=moved.isoformat(),
    )
    if edit:
        await world.hk(
            "update_completion", task_id=task["id"], ts=moved.isoformat(), note="Mine"
        )
    assert world.store.state["services"] == {}
    assert world.item(job)["start"]["date"] == _day(-50)
    assert task["next_due"][:10] == world.due(job)["date_limit"]
    assert [name for name, _ in world.events] == ["car_keeper_item_updated"]
    await world.change("update_item", item_id=job, name="Oil 2")
    assert [c["ts"] for c in task["completions"]] == [moved.isoformat()]


async def test_a_sensor_task_counts_its_time_from_the_job(world) -> None:
    job = await world.job(
        interval_distance=10000, interval_months=12, last_date=_day(-360)
    )
    task = world.task(job)
    assert task_plan.local_date(
        task["last_completed"], dt_util.get_default_time_zone()
    ) == _day(-360)
    later = dt_util.now() + dt.timedelta(days=10)
    world.model.now = lambda: later
    # The first look takes the odometer, because the last service has no reading.
    world.model.tick()
    world.model.tick()
    assert task["next_due"] is not None


# ── 7. A corrected service ───────────────────────────────────────────────────


async def test_a_corrected_service_reaches_home_keeper(world) -> None:
    job = await world.job(interval_distance=10000, interval_months=12)
    service = await world.log(job, cost=50, notes="Old")
    await world.change(
        "update_service",
        service_id=service,
        date=_day(-10),
        cost=45,
        notes="New",
        reading=19500,
    )
    tz = dt_util.get_default_time_zone()
    entry = world.entry_of(service, job)
    assert task_plan.local_date(entry["ts"], tz) == _day(-10)
    assert (entry["cost"], entry["note"], entry["reading"]) == (45, "New", 19500)
    assert len([c for c in world.task(job)["completions"] if "cost" in c]) == 1
    assert world.task(job)["sensor"]["baseline"] == 19500
    assert world.service(service)["hk_completions"][job]["ts"] == entry["ts"]
    # The move of the sync is not a new service.
    assert list(world.store.state["services"]) == [service]
    await world.change("update_service", service_id=service, cost=None, notes="")
    assert not {"cost", "note"} & set(world.entry_of(service, job))


# ── 8. A completion that a user changes in Home Keeper ───────────────────────


async def test_a_completion_that_moves_is_the_same_service(world) -> None:
    part = world.add_part()
    oil = await world.job(interval_distance=10000)
    wipers = await world.job(name="Wipers", interval_months=6)
    service = await world.log(oil, wipers, shop="Ann's", parts_used=[part], cost=30)
    before = world.service(service)["hk_completions"][oil]["ts"]
    world.events.clear()
    target = dt_util.now() - dt.timedelta(days=3)
    await world.hk(
        "move_completion",
        task_id=world.task(oil)["id"],
        old_ts=before,
        new_completed_at=target.isoformat(),
    )
    row = world.service(service)
    assert list(world.store.state["services"]) == [service]
    assert (row["date"], row["shop"], row["cost"]) == (_day(-3), "Ann's", 30)
    assert row["parts_used"] == [part] and row["items"] == [oil, wipers]
    assert row["hk_completions"][oil]["ts"] == target.isoformat()
    assert [name for name, _ in world.events] == ["car_keeper_service_updated"]
    # The completion of the other job goes to the same date.
    assert world.entry_of(service, wipers)["ts"][:10] == _day(-3)


async def test_an_edit_in_home_keeper_reaches_the_service(world) -> None:
    job = await world.job(interval_distance=10000)
    service = await world.log(job, shop="Ann's", cost=30, notes="Old")
    entry = world.entry_of(service, job)
    await world.hk(
        "update_completion",
        task_id=world.task(job)["id"],
        ts=entry["ts"],
        note="New",
        cost=35,
        reading=19900,
    )
    row = world.service(service)
    assert (row["notes"], row["cost"], row["reading"]) == ("New", 35, 19900)
    assert row["shop"] == "Ann's"
    assert world.calls("update_completion") == [world.calls("update_completion")[0]]


async def test_an_undo_in_home_keeper_still_deletes_the_service(world) -> None:
    job = await world.job(interval_months=6)
    service = await world.log(job)
    ts = world.entry_of(service, job)["ts"]
    await world.hk("delete_completion", task_id=world.task(job)["id"], ts=ts)
    assert world.store.state["services"] == {}


async def test_a_filled_reading_does_not_follow_a_service_to_an_old_date(world) -> None:
    world.knew(-100, 15000)
    job = await world.job(interval_distance=10000)
    await world.change("set_odometer", car_id=world.car_id, value=24000)
    service = await world.log(job)
    assert world.due(job)["distance_limit"] == 34000
    target = dt_util.now() - dt.timedelta(days=90)
    await world.hk(
        "move_completion",
        task_id=world.task(job)["id"],
        old_ts=world.entry_of(service, job)["ts"],
        new_completed_at=target.isoformat(),
    )
    assert world.service(service)["reading"] is None
    assert world.due(job)["distance_limit"] == 25000
    assert world.entry_of(service, job)["reading"] == 15000
    assert world.task(job)["sensor"]["baseline"] == 15000


async def test_a_note_in_home_keeper_types_no_reading(world) -> None:
    world.knew(-40, 20000)
    job = await world.job(interval_distance=10000)
    service = await world.log(job, date=_day(-30))
    entry = world.entry_of(service, job)
    assert entry["reading"] == 20000
    await world.hk(
        "update_completion",
        task_id=world.task(job)["id"],
        ts=entry["ts"],
        note="New",
        reading=20000,
    )
    row = world.service(service)
    assert (row["notes"], row["reading"]) == ("New", None)


async def test_an_old_note_does_not_undo_a_correction(world) -> None:
    job = await world.job(interval_months=6)
    service = await world.log(job, cost=30)
    ts = world.entry_of(service, job)["ts"]
    for name in ("move_completion", "update_completion"):
        world.fake["fail_ours"].add(name)
    await world.change("update_service", service_id=service, cost=45, date=_day(-12))
    task_id = world.task(job)["id"]
    await world.hk("update_completion", task_id=task_id, ts=ts, note="x", cost=30)
    world.fake["fail_ours"].clear()
    await world.sync.async_pass()
    row = world.service(service)
    assert (row["cost"], row["date"]) == (45, _day(-12))
    entry = world.entry_of(service, job)
    assert entry["cost"] == 45 and entry["ts"][:10] == _day(-12)


async def test_2_undos_of_1_task_at_the_same_time(world) -> None:
    job = await world.job(interval_months=6)
    old, new = await world.log(job, date=_day(-40)), await world.log(job)
    task_id = world.task(job)["id"]
    stamps = [world.entry_of(s, job)["ts"] for s in (old, new)]
    # The 2 events come in 1 turn of the event loop.
    for ts in stamps:
        world.model.delete_completion(task_id, ts)
    await world.settle()
    assert world.store.state["services"] == {}


async def test_an_import_that_changes_a_service_reaches_home_keeper(world) -> None:
    job, other = await world.job(interval_months=6), await world.job(interval_months=9)
    service = await world.log(job, cost=40)
    backup = import_export.export_document(world.store.state, "1")
    await world.change(
        "update_service", service_id=service, items=[job, other], cost=55
    )
    undone = world.entry_of(service, other)["ts"]
    assert world.entry_of(service, job)["cost"] == 55
    plan = import_export.plan_import(
        world.store.state, backup, entity_ids=set(), today="2026-06-01"
    )
    await world.store.import_plan(plan)
    await world.settle()
    assert world.service(service)["items"] == [job]
    assert world.entry_of(service, job)["cost"] == 40
    assert undone not in [c["ts"] for c in world.task(other)["completions"]]


async def test_a_service_is_saved_2_times(world, monkeypatch) -> None:
    """The service, then its completion. A wait for a reply is no write to the disk."""
    job = await world.job(interval_distance=10000)
    saves = []
    save = world.store._storage.async_save

    async def _save(data) -> None:
        saves.append(data)
        await save(data)

    monkeypatch.setattr(world.store._storage, "async_save", _save)
    service = await world.log(job)
    assert world.service(service)["hk_completions"][job].keys() == {"task_id", "ts"}
    assert len(saves) == 2


async def test_an_old_reading_goes_when_the_task_takes_readings_again(world) -> None:
    job = await world.job(interval_distance=10000, interval_months=12)
    service = await world.log(job, reading=20500)
    await world.change("update_item", item_id=job, interval_distance=None)
    # Home Keeper takes no reading on a task with only a time limit.
    await world.change("update_service", service_id=service, reading=20100)
    assert world.entry_of(service, job)["reading"] == 20500
    await world.change("update_item", item_id=job, interval_distance=10000)
    assert world.entry_of(service, job)["reading"] == 20100
    assert "stale" not in world.service(service)["hk_completions"][job]


# ── 9. The unit of a car ─────────────────────────────────────────────────────


@pytest.mark.parametrize("has_start", [True, False])
async def test_a_change_of_the_unit_converts_the_meter(world, has_start) -> None:
    job = await world.job(interval_distance=10000)
    if not has_start:
        world.item(job)["start"]["reading"] = None
    await world.change("update_car", car_id=world.car_id, unit="mi")
    sensor = world.task(job)["sensor"]
    assert sensor["unit"] == "mi" and sensor["target"] == 6214
    assert sensor["baseline"] == pytest.approx(12427.4)


# ── 10. Home Keeper stops ────────────────────────────────────────────────────


def _issues(hass: Any) -> set[str]:
    return {i for (domain, i) in ir.async_get(hass).issues if domain == DOMAIN}


async def test_a_stop_deletes_the_repair_issue(hass, persons) -> None:
    entry = MockConfigEntry(domain=DOMAIN, options={"unit": "km"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert _issues(hass) == {"home_keeper_not_set_up"}
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert _issues(hass) == set()


async def test_a_reload_of_home_keeper_keeps_the_tab(world, hass, hk_entry) -> None:
    link = world.entry.runtime_data.home_keeper
    tabs = hass.data["home_keeper_panel_tabs"]
    (tab,) = tabs.tabs()
    assert await hass.config_entries.async_unload(hk_entry.entry_id)
    await world.settle()
    assert not link.available
    assert _issues(hass) == set() and tabs.tabs() == [tab]
    job = await world.job(interval_months=6)
    assert world.item(job)["hk_task_id"] is None
    assert await hass.config_entries.async_setup(hk_entry.entry_id)
    await world.settle()
    assert link.available and tabs.tabs() == [tab]
    assert world.task(job)["name"] == "Oil"
    async_fire_time_changed(
        hass, dt_util.utcnow() + dt.timedelta(seconds=home_keeper.RELOAD_GRACE_S + 1)
    )
    await world.settle()
    assert _issues(hass) == set() and tabs.tabs() == [tab]


async def test_a_new_home_keeper_entry_gets_the_tab_again(
    world, hass, hk_entry
) -> None:
    """The removal of the entry of Home Keeper also clears its tabs."""
    tabs = hass.data["home_keeper_panel_tabs"]
    assert await hass.config_entries.async_remove(hk_entry.entry_id)
    tabs.clear()
    await world.settle()
    assert _issues(hass) == {"home_keeper_not_set_up"}
    again = MockConfigEntry(domain=HK, title="Home Keeper")
    again.add_to_hass(hass)
    assert await hass.config_entries.async_setup(again.entry_id)
    await world.settle()
    assert len(tabs.tabs()) == 1 and _issues(hass) == set()


# ── 12. The odometer sensor ──────────────────────────────────────────────────


async def _sensor_car(world: World, hass: Any) -> tuple[str, str]:
    from homeassistant.helpers import entity_registry as er

    sensor = er.async_get(hass).async_get_or_create(
        "sensor", "demo", "odo", suggested_object_id="odo"
    )
    attributes = {"unit_of_measurement": "km"}
    hass.states.async_set(sensor.entity_id, "30000", attributes)
    car = await world.add_car(
        name="Linked", odometer_source="entity", odometer_entity_id=sensor.entity_id
    )
    return car, sensor.entity_id


async def test_the_car_follows_a_renamed_sensor(world, hass) -> None:
    from homeassistant.helpers import entity_registry as er

    car, entity_id = await _sensor_car(world, hass)
    er.async_get(hass).async_update_entity(entity_id, new_entity_id="sensor.new")
    await world.settle()
    odometer = world.store.state["cars"][car]["odometer"]
    assert odometer["entity_id"] == "sensor.new"
    hass.states.async_set("sensor.new", "30500", {"unit_of_measurement": "km"})
    await world.settle()
    assert world.store.state["cars"][car]["odometer"]["value"] == 30500


async def test_a_sensor_that_is_gone_shows_an_issue(world, hass, freezer) -> None:
    car, entity_id = await _sensor_car(world, hass)
    # The car stood still for a week. Its sensor worked all the time.
    freezer.tick(dt.timedelta(days=7))

    async def _check(hours: float) -> set[str]:
        freezer.tick(dt.timedelta(hours=hours))
        async_fire_time_changed(hass, dt_util.utcnow())
        await world.settle()
        return _issues(hass)

    def _odometer() -> dict[str, Any]:
        return world.store.state["cars"][car]["odometer"]

    assert await _check(2) == set() and "gone_since" not in _odometer()
    hass.states.async_set(entity_id, "unavailable")
    assert await _check(2) == set() and "gone_since" in _odometer()
    assert await _check(70) == set()
    assert await _check(3) == {f"odometer_gone_{car}"}
    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"odometer_gone_{car}")
    assert issue.translation_placeholders == {"car": "Linked", "entity": entity_id}
    hass.states.async_set(entity_id, "30100", {"unit_of_measurement": "km"})
    await world.settle()
    assert _issues(hass) == set() and "gone_since" not in _odometer()
    # A value that no odometer has is the same as no value.
    hass.states.async_set(entity_id, "4294967295", {"unit_of_measurement": "km"})
    assert await _check(2) == set() and _odometer()["value"] == 30100
    assert await _check(73) == {f"odometer_gone_{car}"}
    hass.states.async_set(entity_id, "30200", {"unit_of_measurement": "km"})
    await world.settle()
    assert _issues(hass) == set() and _odometer()["value"] == 30200
    # A new sensor and a deleted car remove the issue too.
    hass.states.async_remove(entity_id)
    await _check(2)
    assert await _check(80) == {f"odometer_gone_{car}"}
    await world.change("update_car", car_id=car, odometer_source="manual")
    assert _issues(hass) == set()


async def test_the_issue_of_a_lower_value_goes_with_its_cause(world, hass) -> None:
    """A delete, a typed odometer and a higher value end it, not only a correction."""
    car, entity_id = await _sensor_car(world, hass)
    unit = {"unit_of_measurement": "km"}

    async def _lower() -> None:
        for value in ("100", "90"):
            hass.states.async_set(entity_id, value, unit)
            await world.settle()
        assert _issues(hass) == {f"odometer_decreased_{car}"}

    await _lower()
    # The form of a car sends its source each time.
    same = {"odometer_source": "entity", "odometer_entity_id": entity_id}
    await world.change("update_car", car_id=car, name="Renamed", **same)
    assert _issues(hass) == {f"odometer_decreased_{car}"}
    hass.states.async_set(entity_id, "30200", unit)
    await world.settle()
    assert _issues(hass) == set()
    await _lower()
    await world.change("update_car", car_id=car, odometer_source="manual")
    assert _issues(hass) == set()
    await world.change(
        "update_car",
        car_id=car,
        odometer_source="entity",
        odometer_entity_id=entity_id,
    )
    await _lower()
    await world.change("delete_car", car_id=car)
    assert _issues(hass) == set()


async def test_a_service_that_goes_during_the_save_is_no_error(
    world, monkeypatch
) -> None:
    job = await world.job(interval_months=6)
    service = await world.log(job)
    commit = world.store._commit

    async def _slow(fired: list[Any]) -> None:
        await commit(fired)
        world.store.state["services"].clear()

    monkeypatch.setattr(world.store, "_commit", _slow)
    assert (await world.store.update_service(service, {"cost": 5}))["cost"] == 5
    data = {"items": [job], "cost": 7}
    assert (await world.store.log_service(world.car_id, data))["cost"] == 7


# ── 13. The events of a deleted car ──────────────────────────────────────────


async def test_a_deleted_car_fires_an_event_for_each_record(world) -> None:
    job = await world.job(interval_months=6)
    service = await world.log(job)
    world.events.clear()
    await world.change("delete_car", car_id=world.car_id)
    assert [name for name, _ in world.events] == [
        "car_keeper_item_removed",
        "car_keeper_service_removed",
        "car_keeper_car_removed",
    ]
    assert world.events[1][1]["service_id"] == service


# ── What a user does in Home Keeper stays ────────────────────────────────────


async def test_a_start_entry_keeps_the_words_of_a_user(world) -> None:
    job = await world.job(interval_distance=5000, last_date=_day(-90))
    task = world.task(job)
    (entry,) = task["completions"]
    wrote = {
        "note": "Own work",
        "cost": 12.5,
        "who": "person.ann",
        "photo": "/api/image/1",
    }
    kept = {k: entry[k] for k in ("reading",) if k in entry}
    await world.hk(
        "update_completion", task_id=task["id"], ts=entry["ts"], **wrote, **kept
    )
    await world.change("update_item", item_id=job, name="Renamed")
    world.knew(-100, 15000)
    world.item(job)["start"]["reading"] = 15000.0
    await world.change("update_car", car_id=world.car_id, unit="mi")
    (entry,) = world.task(job)["completions"]
    assert wrote.items() <= entry.items()
    assert entry["reading"] == world.item(job)["start"]["reading"] != 15000.0


async def test_the_cost_of_a_second_job_stays(world) -> None:
    jobs = [await world.job(interval_months=n) for n in (6, 12)]
    service = await world.log(*jobs, cost=80.0)
    done = world.service(service)["hk_completions"][jobs[1]]
    await world.hk("update_completion", task_id=done["task_id"], ts=done["ts"], cost=55)
    assert world.service(service)["cost"] == 80.0
    await world.change("update_service", service_id=service, notes="New", cost=90.0)
    costs = [world.entry_of(service, job).get("cost") for job in jobs]
    assert costs == [90.0, 55]
    # The cost of the service moves to the job that is the first one now.
    await world.change(
        "update_service", service_id=service, items=jobs[::-1], cost=70.0
    )
    costs = [world.entry_of(service, job).get("cost") for job in jobs]
    assert costs == [None, 70.0]


async def test_a_due_date_of_a_user_stays(world) -> None:
    job = await world.job(interval_distance=5000, interval_months=6)
    limits = {"interval_distance": None, "interval_months": 6}
    world.fake["fail_ours"] = {"snooze_task"}
    await world.change("update_item", item_id=job, **limits)
    today = dt_util.now().date().isoformat()
    assert world.task(job)["next_due"][:10] == today
    # A date that Home Keeper refused is sent again.
    world.fake["fail_ours"] = set()
    await world.sync.async_pass()
    limit = world.sync._date_limits()[job]
    assert world.task(job)["next_due"][:10] == limit > today
    await world.hk("set_due_today", task_id=world.task(job)["id"])
    await world.change("update_item", item_id=job, name="Renamed")
    assert world.task(job)["next_due"][:10] == today
    assert len(world.calls("snooze_task")) == 2
    # An undo with no pass after the completion makes the task due at once.
    await world.hk("complete_task", task_id=world.task(job)["id"])
    (entry,) = world.task(job)["completions"]
    assert world.item(job)["hk_due"] is None
    await world.hk("delete_completion", task_id=world.task(job)["id"], ts=entry["ts"])
    assert world.task(job)["next_due"][:10] == limit


# ── All together ─────────────────────────────────────────────────────────────


FALLIBLE = (
    "snooze_task",
    "add_task",
    "complete_task",
    "delete_completion",
    "move_completion",
    "set_task_consumable",
    "update_completion",
    "update_task",
)


async def _random_step(world: World, rng: random.Random) -> None:
    items = sorted(world.store.state["items"])
    services = sorted(world.store.state["services"])
    held = [
        (d["task_id"], d["ts"])
        for s in services
        for d in world.service(s)["hk_completions"].values()
        if d["task_id"] in world.model.tasks
    ]
    kinds = ["job"] * 2
    if items:
        kinds += ["log"] * 4 + ["switch", "complete", "drive", "unit", "limits"]
    if services:
        kinds += ["edit"] * 3 + ["delete"]
    if held:
        kinds += ["move"] * 2 + ["change"] * 2 + ["undo"]
    kind = rng.choice(kinds)
    if kind == "job" and len(items) < 5:
        fields = rng.choice(
            [
                {"interval_distance": 5000, "interval_months": 12},
                {"interval_distance": 5000},
                {"interval_months": 6},
                {"kind": "date", "due_date": _day(20), "interval_months": 12},
            ]
        )
        if rng.random() < 0.3:
            fields["last_date"] = _day(-rng.choice([10, 100]))
        await world.job(name=f"Job {len(items)}", add_task=rng.random() < 0.8, **fields)
    elif kind == "limits":
        item_id = rng.choice(items)
        if world.item(item_id)["kind"] != "date":
            change = rng.choice(
                [
                    {"interval_distance": None, "interval_months": 6},
                    {"interval_distance": 5000, "interval_months": 12},
                    {"interval_months": 3},
                ]
            )
            await world.change("update_item", item_id=item_id, **change)
    elif kind == "log":
        jobs = rng.sample(items, rng.randint(1, len(items)))
        fields = {"date": _day(-rng.choice([0, 0, 5, 300])), "shop": "Ann's"}
        if rng.random() < 0.5:
            fields["cost"] = rng.choice([10.0, 20.0])
        await world.log(*jobs, **fields)
    elif kind == "switch":
        key = rng.choice(["enabled", "add_task"])
        value = rng.random() < 0.6
        await world.change("update_item", item_id=rng.choice(items), **{key: value})
    elif kind == "drive":
        value = world.store.state["cars"][world.car_id]["odometer"]["value"]
        value += rng.randint(0, 3000)
        await world.change("set_odometer", car_id=world.car_id, value=value)
    elif kind == "unit":
        unit = rng.choice(["km", "mi"])
        await world.change("update_car", car_id=world.car_id, unit=unit)
    elif kind == "edit":
        change = rng.choice(
            [
                {"date": _day(-rng.randint(0, 50))},
                {"cost": rng.choice([None, 33.0])},
                {"notes": rng.choice(["", "Corrected"])},
                {"items": rng.sample(items, rng.randint(1, len(items)))},
            ]
        )
        service_id = rng.choice(services)
        await world.change("update_service", service_id=service_id, **change)
    elif kind == "delete":
        await world.change("delete_service", service_id=rng.choice(services))
    elif kind == "complete" and world.model.tasks:
        when = dt_util.now() - dt.timedelta(days=rng.choice([0, 40]), minutes=1)
        task_id = rng.choice(sorted(world.model.tasks))
        await world.hk("complete_task", task_id=task_id, completed_at=when.isoformat())
    elif held:
        task_id, ts = rng.choice(held)
        if kind == "move":
            new = dt_util.now() - dt.timedelta(
                days=rng.randint(0, 90), seconds=rng.randint(1, 3000)
            )
            await world.hk(
                "move_completion",
                task_id=task_id,
                old_ts=ts,
                new_completed_at=new.isoformat(),
            )
        elif kind == "change":
            await world.hk("update_completion", task_id=task_id, ts=ts, note="Edited")
        else:
            await world.hk("delete_completion", task_id=task_id, ts=ts)


@pytest.mark.parametrize("seed", range(8))
async def test_a_random_walk(world, seed) -> None:
    rng = random.Random(seed)
    tz = dt_util.get_default_time_zone()
    for _ in range(30):
        if rng.random() < 0.3:
            name = rng.choice(FALLIBLE)
            # Only the calls of the sync fail. The step of the user is not one.
            world.fake["fail_ours"] = {name}
        await _random_step(world, rng)
        world.fake["fail_ours"] = set()
        await world.sync.async_pass()
        await world.settle()
        sync = world.sync
        dates = sync._date_limits()
        wants = {
            item_id: task_plan.desired_task(
                item,
                world.store.state["cars"][world.car_id],
                entity_id=sync._entity_ids()[world.car_id],
                device_id=sync._device_ids()[world.car_id],
                date_limit=dates.get(item_id),
            )
            for item_id, item in world.store.state["items"].items()
        }
        assert sync._steps.failed == {}
        sync_invariants.check(
            task_plan, world.store.state, world.model, wants, tz, is_strict=False
        )
        for row in world.store.state["services"].values():
            assert row["shop"] == "Ann's" or row["origin"] == "home_keeper"
