"""Component tests: a big pass of the Home Keeper sync keeps the event loop free.

A service call or a store write can finish with no real wait. Then a pass with many
steps runs as 1 long step of the event loop, and Home Assistant logs a slow callback.
The tests count the turns of the loop during a pass. That count does not depend on
the speed of the machine.
"""

from __future__ import annotations

import asyncio
from typing import Any

from custom_components.car_keeper import projections

CARS = 6
JOBS = 12


async def _big_store(hass, call, entry) -> list[str]:
    """6 cars with real entities, and 12 jobs each that Home Keeper has no task for."""
    car_ids = [
        (await call("add_car", {"name": f"Car {n}", "odometer": 1000}))["car"]["id"]
        for n in range(CARS)
    ]
    await hass.async_block_till_done(wait_background_tasks=True)
    items = entry.runtime_data.store.state["items"]
    for car_id in car_ids:
        for n in range(JOBS):
            item_id = f"{car_id}-{n}"
            items[item_id] = {
                "id": item_id,
                "car_id": car_id,
                "name": f"Job {n}",
                "kind": "distance",
                "interval_distance": 5000 + n,
                "interval_months": 6,
                "enabled": True,
                "add_task": True,
                "parts": [],
                "last_done": None,
            }
    return car_ids


async def test_a_big_pass_yields_to_the_loop_after_each_step(
    hass, setup_entry, call
) -> None:
    await _big_store(hass, call, setup_entry)
    fake: dict[str, Any] = hass.data["home_keeper_fake"]
    before = len(fake["calls"])
    turns = 0
    running = True

    async def count_turns() -> None:
        nonlocal turns
        while running:
            await asyncio.sleep(0)
            turns += 1

    counter = asyncio.create_task(count_turns())
    await setup_entry.runtime_data.sync.async_pass()
    running = False
    await counter
    steps = len(fake["calls"]) - before
    assert steps >= CARS * JOBS
    # Each Home Keeper call is a step, so the loop gets a turn after each call.
    assert turns >= steps


async def test_the_entities_of_a_car_share_one_summary_for_each_store_revision(
    hass, setup_entry, call, monkeypatch
) -> None:
    car_ids = await _big_store(hass, call, setup_entry)
    coordinator = setup_entry.runtime_data
    runs: list[str] = []
    real = projections.car_summary

    def counting(state: dict[str, Any], car_id: str, today: str) -> dict[str, Any]:
        runs.append(car_id)
        return real(state, car_id, today)

    monkeypatch.setattr(projections, "car_summary", counting)

    async def no_check(day: str) -> None:
        """The due check has its own summaries. The test counts the entities only."""

    monkeypatch.setattr(coordinator.store, "check_due", no_check)
    revision = coordinator.store.revision
    await call("set_odometer", {"car_id": car_ids[0], "value": 1500})
    await hass.async_block_till_done(wait_background_tasks=True)
    # Each car has 5 entities that read the summary. A store revision computes the
    # summary of a car at most 1 time, so the entities do not multiply the work.
    writes = coordinator.store.revision - revision
    assert writes > 1
    assert sorted(set(runs)) == sorted(set(car_ids))
    assert len(runs) <= len(car_ids) * (writes + 1)
    first = coordinator.car_summary(car_ids[0], "2026-01-01")
    assert coordinator.car_summary(car_ids[0], "2026-01-01") is first
    assert coordinator.car_summary(car_ids[0], "2026-01-02") is not first
