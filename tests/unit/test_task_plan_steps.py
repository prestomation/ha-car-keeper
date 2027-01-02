"""Unit tests for the steps of the plan that keep the history, the stock and the dates.

``test_reconcile_stateful.py`` runs the steps against a model of Home Keeper. These
tests name the exact step for each case.
"""

from __future__ import annotations

import ex.task_plan as tp
import pytest
from test_task_plan import (
    CAR,
    SEED,
    TZ,
    _floating,
    _item,
    _linked,
    _ours,
    _plan,
    _seen,
    _service,
)

PARTS = [{"asset_id": "a", "part_id": "p", "quantity": 1}]
#: A service that was logged before the task of :func:`_ours` was made.
OLD = {"items": ["i"], "date": "2025-12-01", "logged": "2025-12-01T09:00:00+01:00"}
#: The Home Keeper completion of :func:`_service`.
TS = "2026-03-01T09:00:00+02:00"


def _steps(plan):
    return {kind: steps for kind, steps in plan.items() if steps}


def _km(**car):
    """The odometer of the car in the plan."""
    return {**CAR, **car}


def _plan_car(car, items, tasks, services=None, **kw):
    state = {
        "cars": {"c": car},
        "items": {i["id"]: i for i in items},
        "services": services or {},
    }
    args = {
        "entity_ids": {"c": "sensor.civic_odometer"},
        "device_ids": {"c": "dev"},
        "date_limits": {},
        "shown": {},
        "overdue": set(),
        "entry_id": "entry",
        "tz": TZ,
        **kw,
    }
    return tp.plan_tasks(state, tasks, **args)


def test_the_order_of_the_steps() -> None:
    order = tp.TASK_STEPS.index
    assert set(_plan([], [])) == set(tp.TASK_STEPS)
    assert order("replays") < order("consumables") < order("completes")
    assert order("completes") < order("arms")
    for step, first in tp.NEEDS.items():
        assert order(first) < order(step)


def test_local_date() -> None:
    assert tp.local_date("2026-03-01T23:30:00+00:00", TZ) == "2026-03-02"
    assert tp.local_date("2026-03-01T23:30:00", TZ) == "2026-03-01"
    assert tp.local_date(None, TZ) is None


# ── The start of a new task ──────────────────────────────────────────────────


def _added(item, services=None):
    return _plan([item], [], services)["adds"][0]["fields"]


def test_a_new_timed_task_counts_from_the_last_service() -> None:
    # A distance job with a time limit needs it too.
    assert _added(_item())["last_completed"] == SEED["ts"]
    assert "last_completed" not in _added(_item(interval_months=None))
    done = {"date": "2026-03-01", "reading": 16000.0, "service_id": "s"}
    fields = _added(_item(last_done=done), {"s": _service(items=["i"])})
    assert fields["last_completed"] == TS
    assert fields["sensor"]["baseline"] == 16000.0
    # The record of the service is gone. Its date is still known.
    assert _added(_item(last_done=done))["last_completed"] == (
        "2026-03-01T12:00:00+01:00"
    )


# ── A change of the unit ─────────────────────────────────────────────────────


NO_READING = {"date": "2026-01-01", "reading": None}


def test_a_baseline_in_the_old_unit_is_converted() -> None:
    miles = _km(unit="mi", odometer={"value": 9942.0})
    item = _item(hk_task_id="t1", interval_distance=9321, start=NO_READING)
    plan = _plan_car(miles, [item], [_linked(baseline=16000.0)])
    (step,) = plan["updates"]
    assert step["fields"]["sensor"]["unit"] == "mi"
    assert step["fields"]["sensor"]["baseline"] == 9941.9
    assert plan["meters"] == []


@pytest.mark.parametrize("unit", [None, "m", "km", "furlong"])
def test_old_baseline_needs_2_known_units(unit) -> None:
    task = _linked(unit=unit, baseline=1000.0)
    expected = 1.0 if unit == "m" else None
    assert tp.old_baseline(task, None, None, "km") == expected
    assert tp.old_baseline(_linked(), None, None, "furlong") is None


def test_a_change_of_the_unit_can_open_a_task_by_mistake() -> None:
    """Home Keeper compared kilometers with a baseline in miles."""
    task = {**_linked(unit="mi", baseline=1000.0, target=9000.0), "next_due": "x"}
    assert tp.due_by_mistake(task, None, unit="km", odometer=16000.0)
    assert not tp.due_by_mistake(task, None, unit="mi", odometer=16000.0)
    assert not tp.due_by_mistake(task, 99999.0, unit="km", odometer=None)
    car = _km(odometer={"value": 16000.0})
    item = _item(hk_task_id="t1", start=NO_READING)
    first, second = _plan_car(car, [item], [task])["updates"]
    assert first["fields"] == {"recurrence_type": "use"}
    assert second["fields"]["recurrence_type"] == "sensor"
    assert second["fields"]["sensor"]["baseline"] == 1609.3
    # The converted distance is at the limit, so the task is due with a reason.
    far = _km(odometer={"value": 16609.3})
    assert len(_plan_car(far, [item], [task])["updates"]) == 1
    near = _km(odometer={"value": 16609.2})
    assert len(_plan_car(near, [item], [task])["updates"]) == 2


# ── Replays, links and stock ─────────────────────────────────────────────────


def test_old_services_come_before_the_part_links() -> None:
    item = _item(hk_task_id="t1", parts=PARTS)
    services = {"old": _service(**OLD), "new": _service(items=["i"])}
    linked = _linked()
    linked["source"]["parts"] = PARTS
    plan = _plan([item], [linked], services)
    assert plan["clears"] == [{"task_id": "t1", "parts": []}]
    assert [s["service_id"] for s in plan["replays"]] == ["old"]
    # The new service takes parts, so it waits for the next plan.
    assert plan["completes"] == plan["consumables"] == []
    free = _plan([item], [_linked()], services)
    assert free["clears"] == [] and len(free["replays"]) == 1
    only_new = _plan([item], [_linked()], {"new": services["new"]})
    assert only_new["consumables"] == [{"task_id": "t1", "parts": PARTS}]
    assert [s["service_id"] for s in only_new["completes"]] == ["new"]


def test_only_the_task_with_old_services_waits() -> None:
    wipers, task = _floating()
    services = {"old": _service(**OLD), "new": _service(items=["j"])}
    plan = _plan([_item(hk_task_id="t1"), wipers], [_linked(), task], services)
    assert [s["item_id"] for s in plan["replays"]] == ["i"]
    assert [s["item_id"] for s in plan["completes"]] == ["j"]


def test_a_service_is_old_only_by_its_time_of_logging() -> None:
    task = {"created": "2026-03-01T08:00:00+01:00"}
    for logged, is_old in (
        ("2026-03-01T07:59:59+01:00", True),
        ("2026-03-01T08:00:00+01:00", False),
        ("2026-03-01T07:59:59", False),
        (None, False),
    ):
        assert tp._is_replay({"logged": logged}, task) is is_old, logged
    early = {"logged": "2025-03-01T07:59:59+01:00"}
    assert not tp._is_replay(early, {"created": None})
    assert not tp._is_replay(early, {"created": "2026-03-01T08:00:00"})


def test_a_part_that_is_gone_is_not_in_the_list() -> None:
    gone = {"asset_id": "a", "part_id": "gone", "quantity": 1}
    item = _item(hk_task_id="t1", parts=[gone, *PARTS])
    plan = _plan([item], [_linked()], parts={("a", "p"), ("b", "gone")})
    assert plan["consumables"] == [{"task_id": "t1", "parts": PARTS}]
    state = {"items": {"i": item, "j": _item(id="j")}}
    assert tp.missing_parts(state, {("a", "p")}) == [("i", "gone")]
    assert tp.missing_parts(state, {("a", "p"), ("a", "gone")}) == []


def test_part_keys() -> None:
    assets = [
        {"id": "a", "parts": [{"id": "p"}, {"name": "no id"}, "bad", {"id": 7}]},
        {"id": "b"},
        {"id": "c", "parts": None},
    ]
    assert tp.part_keys(assets) == {("a", "p"), ("a", "7")}


# ── The completion for the start of a job ────────────────────────────────────


def _bare(task):
    return {**task, "completions": []}


def test_a_timed_task_with_no_completion_gets_its_start() -> None:
    plan = _plan([_item(hk_task_id="t1")], [_bare(_linked())])
    step = {"service_id": None, "item_id": "i", "task_id": "t1", "seen": None}
    fields = {"task_id": "t1", "completed_at": SEED["ts"]}
    assert _steps(plan) == {
        "replays": [{**step, "fields": {**fields, "reading": 1000.0}}]
    }
    # A completion ends a sensor task that is due, so that one waits.
    due = _plan([_item(hk_task_id="t1")], [{**_bare(_linked()), "next_due": "x"}])
    assert _steps(due) == {}
    wipers, task = _floating()
    plan = _plan([wipers], [{**_bare(task), "next_due": "x"}])
    assert _steps(plan) == {
        "replays": [
            {
                **step,
                "item_id": "j",
                "task_id": "t2",
                "fields": {"task_id": "t2", "completed_at": SEED["ts"]},
            }
        ]
    }
    # Home Keeper counts the distance from the reading, so the baseline stays.
    no_reading = _item(hk_task_id="t1", start=NO_READING)
    (only,) = _plan([no_reading], [_bare(_linked(baseline=5.0))])["replays"]
    assert only["fields"] == {**fields, "reading": 5.0}
    unknown = _bare(_linked())
    del unknown["sensor"]["baseline"]
    (only,) = _plan([no_reading], [unknown])["replays"]
    assert only["fields"] == fields
    # The baseline changes in this plan, so the start comes in the next one.
    changes = _plan([no_reading], [_bare(_linked(baseline=5.0, target=1.0))])
    assert changes["updates"] and not changes["replays"]


def test_a_job_with_no_time_limit_needs_no_start() -> None:
    item = _item(hk_task_id="t1", interval_months=None)
    task = _bare(_linked())
    del task["sensor"]["also_every"], task["sensor"]["combinator"]
    assert _steps(_plan([item], [task])) == {}


def test_the_start_goes_when_each_service_is_older() -> None:
    ts = "2025-12-01T09:00:00+01:00"
    held = {"i": {"task_id": "t1", "ts": ts}}
    services = {"s": _service(**OLD, hk_completions=held)}
    task = _linked()
    task["completions"].append({"ts": ts, "cost": 80.0, "reading": 16000.0})
    plan = _plan([_item(hk_task_id="t1")], [task], services)
    assert plan["unseeds"] == [{"task_id": "t1", "ts": SEED["ts"]}]
    later = "2026-03-01T09:00:00+02:00"
    held = {"i": {"task_id": "t1", "ts": later}}
    services["new"] = _service(items=["i"], hk_completions=held)
    task["completions"].append({"ts": later})
    assert _plan([_item(hk_task_id="t1")], [task], services)["unseeds"] == []


def test_the_start_gets_the_reading_of_a_new_unit() -> None:
    start = {"date": "2026-01-01", "reading": 621.4}
    plan = _plan([_item(hk_task_id="t1", start=start)], [_linked(baseline=621.4)])
    assert _steps(plan) == {
        "edits": [
            {
                "service_id": None,
                "item_id": "i",
                "task_id": "t1",
                "ts": SEED["ts"],
                "move_to": None,
                "fields": {"reading": 621.4},
                "seen": None,
            }
        ]
    }
    task = _linked()
    del task["completions"][0]["reading"]
    assert _steps(_plan([_item(hk_task_id="t1")], [task])) == {}


# ── A service that changed ───────────────────────────────────────────────────


def _edited(entry, *, edit=True, **service):
    done = {"task_id": "t1", "ts": TS, **({"edit": True} if edit else {})}
    service = _service(items=["i"], hk_completions={"i": done}, **service)
    task = _linked()
    task["completions"] = [] if entry is None else [SEED, {"ts": TS, **entry}]
    plan = _plan([_item(hk_task_id="t1")], [task], {"s": service})
    return plan["edits"], service


SAME = {"cost": 80.0, "reading": 16000.0}


def test_an_edit_sends_only_what_is_different() -> None:
    assert _edited(SAME, edit=False)[0] == []
    (same,), _ = _edited(SAME)
    assert same == {
        "service_id": "s",
        "item_id": "i",
        "task_id": "t1",
        "ts": TS,
        "move_to": None,
        "fields": None,
        "seen": _seen(items=["i"]),
    }
    (gone,), _ = _edited(None)
    assert gone == same
    (moved,), _ = _edited(SAME, date="2026-02-01")
    assert moved["move_to"] == "2026-02-01T12:00:00+01:00" and not moved["fields"]


def test_an_edit_sends_each_field_because_home_keeper_clears_the_others() -> None:
    have = {**SAME, "photo": "p.jpg", "who": "person.ann", "note": "Old"}
    (step,), _ = _edited(have, cost=None, notes=" New ")
    assert step["fields"] == {"reading": 16000.0, "photo": "p.jpg", "note": "New"}
    # A name that is no person is only in Car Keeper, so the person stays.
    (step,), _ = _edited({**SAME, "who": "person.ann"}, who="Bo", cost=1.0)
    assert step["fields"] == {"cost": 1.0, "reading": 16000.0, "who": "person.ann"}
    (step,), _ = _edited({**SAME}, who="person.bo")
    assert step["fields"] == {**SAME, "who": "person.bo"}
    (step,), _ = _edited({**SAME}, who="Bo", reading=17000.0)
    assert step["fields"] == {"cost": 80.0, "reading": 17000.0}


def test_the_cost_moves_to_the_first_job_that_has_a_task() -> None:
    """A job with no task held no cost. It gets a task, and it is the first job."""
    wipers, task = _floating()
    held = {"j": {"task_id": "t2", "ts": TS}}
    service = _service(items=["i", "j"], hk_completions=held)
    task["completions"] = [SEED, {"ts": TS, "cost": 80.0}]
    plan = _plan([_item(hk_task_id="t1"), wipers], [_linked(), task], {"s": service})
    assert plan["completes"][0]["fields"]["cost"] == 80.0
    (step,) = plan["edits"]
    assert (step["item_id"], step["fields"]) == ("j", {})
    task["completions"][1]["cost"] = 5.0
    plan = _plan([_item(hk_task_id="t1"), wipers], [_linked(), task], {"s": service})
    assert plan["edits"] == []


# ── The next date of a date job ──────────────────────────────────────────────


def _date_job(*, due="2027-03-01", limit="2027-03-01", service=True, **task):
    item = _item(kind="date", interval_distance=None, hk_task_id="t1")
    fields = {"name": "Oil", "device_id": "dev", "recurrence_type": "one-off"}
    task = {**_ours("t1", **fields, due=f"{due}T00:00:00+01:00"), **task}
    held = {"i": {"task_id": "t1", "ts": TS}}
    services = {"s": _service(items=["i"], hk_completions=held)} if service else {}
    plan = _plan([item], [task], services, date_limits={"i": limit})
    return [s["fields"]["due"] for s in plan["arms"]]


def test_a_date_task_gets_its_date_again() -> None:
    done = {"completions": [{"ts": TS, "cost": 80.0}]}
    assert _date_job(**done, limit="2028-03-01") == ["2028-03-01"]
    # Home Keeper arms a task only when the value changes.
    assert _date_job(**done) == ["2027-03-02", "2027-03-01"]
    assert _date_job(**done, next_due="2027-03-01") == []


def test_a_date_task_that_a_user_ended_stays_ended() -> None:
    done = [{"ts": TS, "cost": 80.0}]
    assert _date_job(completions=[*done, {"ts": "2026-04-01T09:00:00+02:00"}]) == []
    after = [{"ts": "2026-04-01T09:00:00+02:00"}]
    before = [{"ts": "2026-02-01T09:00:00+02:00"}]
    assert _date_job(completions=done, skips=after) == []
    assert len(_date_job(completions=done, skips=before)) == 2
    assert _date_job(completions=[], service=False) == []
    # A service that waits for its completion arms the task in the next plan.
    assert _date_job(completions=before) == []


def test_a_new_type_takes_its_date_with_it() -> None:
    item = _item(kind="date", interval_distance=None, hk_task_id="t1")
    plan = _plan([item], [_linked()], date_limits={"i": "2027-03-01"})
    assert plan["arms"] == []
    assert plan["updates"][0]["fields"]["due"] == "2027-03-01"


def test_a_date_job_with_no_next_date() -> None:
    item = _item(kind="date", interval_distance=None, hk_task_id="t1")
    assert _steps(_plan([item], [])) == {"unlinks": [{"item_id": "i"}]}
    waits = _plan([_item(hk_task_id="t1")], [], entity_ids={})
    assert _steps(waits) == {}


# ── A completion that a Home Keeper user changes ─────────────────────────────


def _state(**service):
    held = {"i": {"task_id": "t1", "ts": TS}}
    return {
        "items": {
            "i": _item(hk_task_id="t1"),
            "j": _item(id="j", interval_distance=None, hk_task_id="t2"),
        },
        "services": {"s": {"id": "s", **_service(hk_completions=held, **service)}},
    }


def test_holder() -> None:
    state = _state()
    service, item_id = tp.holder(state, "t1", "2026-03-01T07:00:00+00:00")
    assert (service["id"], item_id) == ("s", "i")
    assert tp.holder(state, "t2", TS) is None
    assert tp.holder(state, "t1", "2026-03-01T07:00:01+00:00") is None


DATA = {"task_id": "t1", "completed_at": TS, "cost": 80.0, "reading": 16000.0}


def _changes(data, item_id="i", **service):
    state = _state(**service)
    return tp.service_changes(state, state["services"]["s"], item_id, data, TZ)


def test_service_changes() -> None:
    assert _changes(DATA) == {}
    moved = {**DATA, "completed_at": "2026-02-28T23:30:00+00:00", "note": "N"}
    assert _changes(moved) == {"notes": "N"}
    moved["completed_at"] = "2026-02-28T22:30:00+00:00"
    assert _changes(moved) == {"date": "2026-02-28", "notes": "N"}
    assert _changes({"completed_at": None}, notes="Old", who="person.ann") == {
        "cost": None,
        "notes": "",
        "who": None,
    }
    assert _changes(DATA, who="Ann") == {}
    assert _changes({**DATA, "who": "person.bo"}, who="Ann") == {"who": "person.bo"}


def test_only_the_job_with_the_cost_changes_the_cost() -> None:
    assert _changes({**DATA, "cost": None}, "j") == {}
    assert _changes({**DATA, "cost": 5.0}, "j") == {}
    assert _changes({**DATA, "cost": 5.0}, "j", cost=None) == {"cost": 5.0}
    assert _changes({**DATA, "cost": None}, "j", cost=None) == {}
    assert _changes({**DATA, "cost": 5.0}) == {"cost": 5.0}


def test_changed_completion() -> None:
    service, item = _service(), _item()
    plain = {"task_id": "t1", "ts": TS}
    cleared = {k: v for k, v in DATA.items() if k != "reading"}
    assert tp.changed_completion(service, item, DATA) == plain
    assert tp.changed_completion(service, item, cleared) == {**plain, "edit": True}
    by_time = _item(interval_distance=None)
    assert tp.changed_completion(service, by_time, cleared) == plain
    no_reading = _service(reading=None)
    assert tp.changed_completion(no_reading, item, cleared) == plain


# ── More than 1 record ───────────────────────────────────────────────────────


def test_a_completion_takes_the_best_reading_of_its_car() -> None:
    state = {
        "cars": {"c": CAR},
        "items": {"i": _item(hk_task_id="t1")},
        "services": {
            "s": {"id": "s", **_service(items=["i"], reading=None)},
            "other": {
                "id": "other",
                **_service(car_id="d", items=[], date="2026-02-20", reading=77.0),
            },
        },
        "readings": {
            "c": [{"ts": "2026-02-01T08:00:00+01:00", "value": 4000.0}],
            "d": [{"ts": "2026-02-10T08:00:00+01:00", "value": 88.0}],
        },
    }
    args = {
        "entity_ids": {"c": "sensor.civic_odometer"},
        "device_ids": {"c": "dev"},
        "date_limits": {},
        "shown": {},
        "overdue": set(),
        "entry_id": "entry",
        "tz": TZ,
    }
    (step,) = tp.plan_tasks(state, [_linked()], **args)["completes"]
    assert step["fields"]["reading"] == 4000.0


def test_a_job_of_no_car_does_not_stop_the_next_job() -> None:
    lost = _item(id="a", car_id="gone")
    plan = _plan([lost, _item(id="b")], [])
    (add,) = plan["adds"]
    assert add["item_id"] == "b"
    assert add["fields"]["managed_by"]["config_entry_id"] == "entry"


def test_2_date_jobs_get_their_dates() -> None:
    fields = {"name": "Oil", "device_id": "dev", "recurrence_type": "one-off"}
    items, tasks, services = [], [], {}
    for n in ("1", "2"):
        items.append(
            _item(id=n, kind="date", interval_distance=None, hk_task_id=f"t{n}")
        )
        tasks.append(
            _ours(
                f"t{n}",
                item_id=n,
                **fields,
                due="2027-03-01",
                completions=[{"ts": TS, "cost": 80.0}],
            )
        )
        held = {n: {"task_id": f"t{n}", "ts": TS}}
        services[n] = _service(items=[n], hk_completions=held)
    limits = {"1": "2027-03-01", "2": "2027-03-01"}
    plan = _plan(items, tasks, services, date_limits=limits)
    assert [s["task_id"] for s in plan["arms"]] == ["t1", "t1", "t2", "t2"]


def test_the_second_lost_completion_is_found_too() -> None:
    """2 services of 1 job and 1 time lost their store writes."""
    task = _linked()
    second = "2026-03-01T09:00:01+02:00"
    task["completions"] += [{"ts": TS}, {"ts": second}]
    services = {"a": _service(items=["i"]), "b": _service(items=["i"])}
    plan = _plan([_item(hk_task_id="t1")], [task], services)
    assert [s["completion"]["ts"] for s in plan["records"]] == [TS, second]
    assert plan["completes"] == []


def test_a_new_service_never_takes_the_time_of_a_completion() -> None:
    task = _linked()
    held = {"i": {"task_id": "t-old", "ts": "x"}}
    early = "2026-03-01T08:59:59+02:00"
    task["completions"] += [{"ts": early}]
    service = _service(items=["i"], hk_completions=held, logged=early)
    plan = _plan([_item(hk_task_id="t1")], [task], {"s": service})
    assert plan["records"][0]["completion"]["ts"] == early


def test_a_new_service_on_the_day_of_the_start_is_a_new_completion() -> None:
    service = _service(
        items=["i"], date="2026-01-01", logged="2026-01-02T09:00:00+01:00"
    )
    plan = _plan([_item(hk_task_id="t1")], [_linked()], {"s": service})
    assert plan["records"] == []
    (step,) = plan["completes"]
    assert step["fields"]["completed_at"] == "2026-01-01T12:00:01+01:00"
    # An older service is the one that the task started with.
    old = {**service, "logged": "2026-01-01T07:00:00+01:00", "date": "2026-01-01"}
    task = _linked()
    task["completions"] = [{"ts": old["logged"]}]
    plan = _plan([_item(hk_task_id="t1")], [task], {"s": old})
    assert len(plan["records"]) == 1 and plan["replays"] == []


def test_a_floating_task_gets_no_reading() -> None:
    wipers, task = _floating()
    wipers["start"] = {"date": "2026-01-01", "reading": 621.4}
    assert task["completions"][0]["reading"] == 1000.0
    assert _steps(_plan([wipers], [task])) == {}


def test_a_task_that_refuses_an_old_service_keeps_its_links() -> None:
    item = _item(hk_task_id="t1", parts=PARTS)
    services = {"old": _service(**OLD), "new": _service(items=["i"])}
    plan = _plan([item], [_linked()], services, stuck={"t1"})
    assert plan["replays"] == plan["clears"] == []
    assert plan["consumables"] == [{"task_id": "t1", "parts": PARTS}]
    assert [s["service_id"] for s in plan["completes"]] == ["new"]
    assert len(_plan([item], [_linked()], services, stuck={"t2"})["replays"]) == 1


def test_a_reading_that_car_keeper_chose_is_marked() -> None:
    services = {"s": _service(items=["i"], reading=None)}
    (step,) = _plan([_item(hk_task_id="t1")], [_linked()], services)["completes"]
    assert step["guess"] == step["fields"]["reading"] == 1000.0
    services = {"s": _service(items=["i"])}
    (step,) = _plan([_item(hk_task_id="t1")], [_linked()], services)["completes"]
    assert "guess" not in step


def _guessed(**done):
    state = _state(reading=None)
    service = state["services"]["s"]
    service["hk_completions"]["i"] |= {"guess": 9000.0, **done}
    return state, service


def test_a_guess_does_not_come_back_as_a_reading() -> None:
    state, service = _guessed()
    data = {**DATA, "reading": 9000.0, "note": "N"}
    assert tp.service_changes(state, service, "i", data, TZ) == {"notes": "N"}
    done = tp.changed_completion(service, state["items"]["i"], data)
    assert done == {"task_id": "t1", "ts": TS, "guess": 9000.0}
    typed = {**DATA, "reading": 9100.0}
    assert tp.service_changes(state, service, "i", typed, TZ) == {"reading": 9100.0}
    done = tp.changed_completion(service, state["items"]["i"], typed)
    assert done == {"task_id": "t1", "ts": TS}
    cleared = {k: v for k, v in DATA.items() if k != "reading"}
    done = tp.changed_completion(service, state["items"]["i"], cleared)
    assert done == {"task_id": "t1", "ts": TS, "edit": True}


def test_a_change_that_waits_wins() -> None:
    state, service = _guessed(edit=True)
    data = {**DATA, "cost": 1.0, "note": "N"}
    assert tp.service_changes(state, service, "i", data, TZ) == {}


def test_a_time_of_logging_with_no_zone_gets_the_zone_of_home_assistant() -> None:
    service = _service(date="2026-02-01", logged="2026-02-01T09:00:00")
    assert tp.completed_at(service, TZ) == "2026-02-01T09:00:00+01:00"


def test_a_completion_that_waits_for_its_undo_is_not_free() -> None:
    service = _service(items=["i"], date="2026-02-01")
    task = _linked()
    ts = tp.completed_at(service, TZ)
    task["completions"] = [*task.get("completions", []), {"ts": ts}]
    state = {"s": service}
    item = _item(hk_task_id="t1")
    assert len(_plan([item], [task], state)["records"]) == 1
    plan = _plan([item], [task], state, undo=[{"task_id": "t1", "ts": ts}])
    assert plan["records"] == []
    (step,) = plan["completes"]
    assert step["fields"]["completed_at"] != ts


def test_a_failed_step_holds_only_the_steps_that_need_it() -> None:
    log = tp.StepLog()
    one, two = {"task_id": "t1"}, {"task_id": "t2"}
    assert not log.skips("clears", one, "c1")
    log.failed["c1"] = "no"
    log.broke("clears", one)
    assert log.stuck == {"t1"}
    assert log.skips("replays", one, "r1")
    assert not log.skips("replays", two, "r2")
    assert not log.skips("completes", one, "d1")
    log.start_plan()
    assert not log.skips("replays", one, "r1")
    # In the next plan, the step that failed waits, and so does the one that needs it.
    assert log.skips("clears", one, "c1")
    assert log.skips("replays", one, "r1")
    log.broke("arms", two)
    assert log.stuck == {"t1"}
