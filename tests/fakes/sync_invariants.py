"""What must be true of Car Keeper and Home Keeper after a sync with no error.

The stateful unit test and the random walk of the component tier check the same rules.
The caller gives the ``task_plan`` module, because each tier loads it in its own way.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from home_keeper_model import HomeKeeperModel, instant

FIELDS = ("name", "device_id", "recurrence_type", "enabled", "interval")
SENSOR_FIELDS = ("entity_id", "attribute", "target", "unit", "also_every")


def item_of(task: dict[str, Any]) -> str:
    """The job of a Car Keeper task."""
    return str(task["source"]["car_keeper"]["item_id"])


def check(
    tp: Any,
    state: dict[str, Any],
    hk: HomeKeeperModel,
    wants: dict[str, dict[str, Any] | None],
    tz: dt.tzinfo,
    *,
    is_strict: bool = True,
) -> None:
    """Check all rules. *wants* holds the task fields of each job, or None.

    With *is_strict* False, a completion can have no cost and no reading. Home Keeper
    keeps the history of a deleted task, with its cost, so the cost does not move to
    another job. A task of a time job has no readings, also when the job gets a distance
    later.
    """
    _check_links(tp, state, hk, wants)
    for item_id, item in state["items"].items():
        task = hk.tasks.get(str(item["hk_task_id"]))
        if task is not None:
            _check_history(tp, state, item_id, task, tz, is_strict)
            if wants[item_id] is not None:
                _check_task(tp, state, item, task, wants[item_id], tz)
    _check_stock(tp, state, hk)


def _check_links(
    tp: Any, state: dict[str, Any], hk: HomeKeeperModel, wants: dict[str, Any]
) -> None:
    by_item: dict[str, list[str]] = {}
    for task in hk.tasks.values():
        by_item.setdefault(item_of(task), []).append(task["id"])
    assert set(by_item) <= set(state["items"]), "a task has no job"
    for item_id, item in state["items"].items():
        mine = by_item.get(item_id, [])
        assert mine == ([item["hk_task_id"]] if item["hk_task_id"] else [])
        assert mine or wants[item_id] is None, "a job has no task"
        if mine and not tp.wants_task(item):
            assert hk.tasks[mine[0]]["enabled"] is False, (
                "the task of a job that is off"
            )


def _check_history(
    tp: Any,
    state: dict[str, Any],
    item_id: str,
    task: dict[str, Any],
    tz: dt.tzinfo,
    is_strict: bool,
) -> None:
    """Each service has 1 completion with its values, and there is no other one."""
    there = {c["ts"]: c for c in task["completions"]}
    held = set()
    for service in state["services"].values():
        if item_id not in service["items"]:
            assert item_id not in service["hk_completions"]
            continue
        done = service["hk_completions"][item_id]
        assert done["task_id"] == task["id"] and "edit" not in done
        entry = there[done["ts"]]
        assert done["ts"] not in held, "2 services have 1 completion"
        held.add(done["ts"])
        assert tp.local_date(entry["ts"], tz) == service["date"]
        assert entry.get("note", "") == (service["notes"] or "").strip()
        if task["recurrence_type"] == "sensor" and service["reading"] is not None:
            have = entry.get("reading", None if is_strict else service["reading"])
            assert have == service["reading"], "the reading"
        linked = [i for i in service["items"] if state["items"][i]["hk_task_id"]]
        if linked[0] == item_id:
            assert not is_strict or entry.get("cost") == service["cost"], "the cost"
    start = (state["items"][item_id]["start"] or {}).get("date")
    for ts in set(there) - held:
        assert ts[:19] == f"{start}T12:00:00", "a completion has no service"


def _check_task(
    tp: Any,
    state: dict[str, Any],
    item: dict[str, Any],
    task: dict[str, Any],
    want: dict[str, Any],
    tz: dt.tzinfo,
) -> None:
    for key in FIELDS:
        if key in want:
            assert task[key] == want[key], key
    base = tp.base(item)
    if "sensor" in want:
        for key in SENSOR_FIELDS:
            assert task["sensor"].get(key) == want["sensor"].get(key), key
        if base["reading"] is not None:
            assert task["sensor"]["baseline"] == base["reading"], "the distance limit"
    if "due" in want:
        assert task["due"][:10] == want["due"]
        latest = max([c["ts"] for c in task["completions"]], key=instant, default=None)
        skipped = [s for s in task["skips"] if latest is None or s["ts"] > latest]
        if not skipped:
            assert task["next_due"] is not None, "a date job has no reminder"
            assert task["next_due"][:10] == want["due"]
    timed = want["recurrence_type"] == "floating" or want.get("sensor", {}).get(
        "also_every"
    )
    if timed and base["date"] and task["next_due"] is None:
        assert task["last_completed"], "the time limit counts from no date"
    if timed and task["last_completed"] and base["date"]:
        assert tp.local_date(task["last_completed"], tz) == base["date"], "time limit"


def _check_stock(tp: Any, state: dict[str, Any], hk: HomeKeeperModel) -> None:
    """A service that is older than the task took nothing from the stock."""
    for service in state["services"].values():
        for item_id, done in service["hk_completions"].items():
            task = hk.tasks.get(done["task_id"])
            if task is None or item_id not in state["items"]:
                continue
            entry = next(c for c in task["completions"] if c["ts"] == done["ts"])
            if instant(service["logged"]) < instant(task["created"]):
                assert "stock_drawn" not in entry, "an old service took parts again"
    for item in state["items"].values():
        task = hk.tasks.get(str(item["hk_task_id"]))
        if task is not None:
            want = [p for p in item["parts"] if hk.part(p["asset_id"], p["part_id"])]
            have = task["source"].get("parts") or []
            assert tp._key(have) == tp._key(want), "the part links"
    for service in state["services"].values():
        costs = [
            c.get("cost")
            for done in service["hk_completions"].values()
            for c in (hk.tasks.get(done["task_id"]) or {"completions": []})[
                "completions"
            ]
            if c["ts"] == done["ts"]
        ]
        # A Home Keeper user can give a second completion a cost of its own.
        assert service["cost"] is None or costs.count(service["cost"]) <= 1, "the cost"
