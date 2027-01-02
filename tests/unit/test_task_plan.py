"""Unit tests for the Home Keeper plan: appliances, tasks, completions and parts."""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import ex.task_plan as tp

ENTRY = "entry"
#: +01:00, and +02:00 in the summer.
TZ = ZoneInfo("Europe/Paris")
#: The completion for the start of the job of :func:`_item`.
SEED = {"ts": "2026-01-01T12:00:00+01:00", "reading": 1000.0}
CAR = {
    "id": "c",
    "name": "Civic",
    "make": "Honda",
    "model": "Civic",
    "area_id": "garage",
    "unit": "km",
    "vin": "VIN1",
    "plate": "ABC",
    "hk_asset_id": None,
}


def _item(**kw):
    base = {
        "id": "i",
        "car_id": "c",
        "name": "Oil",
        "kind": "job",
        "interval_distance": 15000,
        "interval_months": 12,
        "enabled": True,
        "add_task": True,
        "start": {"date": "2026-01-01", "reading": 1000.0},
        "last_done": None,
        "hk_task_id": None,
        "parts": [],
    }
    return {**base, **kw}


def _plan(items, tasks, services=None, undo=(), **kw):
    state = {
        "sync": {"undo": list(undo), "stock": []},
        "cars": {"c": CAR},
        "items": {i["id"]: i for i in items},
        "services": {k: {"id": k, **v} for k, v in (services or {}).items()},
    }
    args = {
        "entity_ids": {"c": "sensor.civic_odometer"},
        "device_ids": {"c": "dev"},
        "date_limits": {},
        "shown": {},
        "overdue": set(),
        "entry_id": ENTRY,
        "tz": TZ,
        **kw,
    }
    return tp.plan_tasks(state, tasks, **args)


def _ours(task_id, item_id="i", **kw):
    return {
        "id": task_id,
        "managed_by": tp.managed_by(ENTRY),
        "source": {"car_keeper": {"item_id": item_id}},
        "created": "2026-01-01T08:00:00+01:00",
        "completions": [dict(SEED)],
        "skips": [],
        "next_due": None,
        **kw,
    }


def test_managed_by() -> None:
    assert tp.managed_by("e", car_id="c") == {
        "integration": "car_keeper",
        "display_name": "Car Keeper",
        "icon": "mdi:car-wrench",
        "config_entry_id": "e",
        "deletion_protected": True,
        "car_id": "c",
    }


def test_the_appliance_has_no_vin_and_no_plate() -> None:
    want = tp.desired_asset(CAR, "dev")
    assert want == {
        "name": "Civic",
        "manufacturer": "Honda",
        "model": "Civic",
        "area_id": "garage",
        "device_id": "dev",
    }
    assert tp.desired_asset({"name": "X", "area_id": None}, None) == {
        "name": "X",
        "manufacturer": "",
        "model": "",
    }


def test_plan_assets() -> None:
    cars = {"c": CAR, "d": {**CAR, "id": "d", "name": "Fit", "hk_asset_id": "a2"}}
    assets = [
        {"id": "x", "managed_by": {"integration": "other"}},
        {
            "id": "a2",
            "managed_by": {"integration": "car_keeper", "car_id": "d"},
            "name": "Old",
            "manufacturer": "Honda",
            "model": "Civic",
            "area_id": "garage",
            "device_id": "dev-d",
        },
        {"id": "a3", "managed_by": {"integration": "car_keeper", "car_id": "d"}},
        {"id": "a4", "managed_by": {"integration": "car_keeper", "car_id": "gone"}},
        {"id": "a5", "managed_by": None},
    ]
    plan = tp.plan_assets(
        cars, assets, device_ids={"c": "dev", "d": "dev-d"}, entry_id=ENTRY
    )
    assert plan["adds"] == [
        {
            "car_id": "c",
            "fields": {
                **tp.desired_asset(CAR, "dev"),
                "managed_by": {
                    **tp.managed_by(ENTRY, car_id="c"),
                    "locked_fields": ["name"],
                },
            },
        }
    ]
    assert plan["binds"] == []
    assert plan["updates"] == [{"asset_id": "a2", "fields": {"name": "Fit"}}]
    assert plan["releases"] == [{"asset_id": "a3"}, {"asset_id": "a4"}]
    assert tp.plan_assets(cars, [], device_ids={}, entry_id=ENTRY)["adds"] == []
    moved = {**assets[1], "device_id": "elsewhere", "name": "Fit"}
    plan = tp.plan_assets(
        {"d": cars["d"]}, [moved], device_ids={"d": "dev-d"}, entry_id=ENTRY
    )
    assert plan["updates"] == []
    bind = tp.plan_assets(
        {"d": {**cars["d"], "hk_asset_id": None}},
        assets[1:2],
        device_ids={"d": "dev-d"},
        entry_id=ENTRY,
    )
    assert bind["binds"] == [{"car_id": "d", "asset_id": "a2"}]


def test_base() -> None:
    assert tp.base(_item()) == {"date": "2026-01-01", "reading": 1000.0}
    done = _item(last_done={"date": "2026-05-01", "reading": None})
    assert tp.base(done) == {"date": "2026-05-01", "reading": None}
    assert tp.base({"start": {}, "last_done": None}) == {"date": None, "reading": None}


def _want(item, entity="sensor.o", limit=None):
    return tp.desired_task(
        item, CAR, entity_id=entity, device_id="dev", date_limit=limit
    )


def test_desired_task_kinds() -> None:
    assert _want(_item()) == {
        "name": "Oil",
        "device_id": "dev",
        "enabled": True,
        "recurrence_type": "sensor",
        "sensor": {
            "entity_id": "sensor.o",
            "attribute": "reading",
            "mode": "usage",
            "target": 15000.0,
            "unit": "km",
            "also_every": {"interval": 12, "unit": "months"},
            "combinator": "any",
        },
    }
    assert "also_every" not in _want(_item(interval_months=None))["sensor"]
    assert _want(_item(), entity=None) is None
    assert _want(_item(interval_distance=None)) == {
        "name": "Oil",
        "device_id": "dev",
        "enabled": True,
        "recurrence_type": "floating",
        "interval": 12,
        "unit": "months",
    }
    date = _item(kind="date", interval_distance=None)
    assert _want(date) is None
    assert _want(date, limit="2027-03-01") == {
        "name": "Oil",
        "device_id": "dev",
        "enabled": True,
        "recurrence_type": "one-off",
        "due": "2027-03-01",
    }
    assert _want(_item(add_task=False)) is None
    assert _want(_item(enabled=False)) is None
    assert _want(_item(interval_distance=None, interval_months=None)) is None


def test_a_job_with_no_limit_has_no_task() -> None:
    none = {"interval_distance": None, "interval_months": None}
    assert not any(_plan([_item(**none)], []).values())
    # A task that it has goes off, and keeps its history. A new limit turns it on.
    plan = _plan([_item(hk_task_id="t1", **none)], [_linked()])
    assert plan["updates"] == [{"task_id": "t1", "fields": {"enabled": False}}]
    off = {**_linked(), "enabled": False}
    assert not any(_plan([_item(hk_task_id="t1", **none)], [off]).values())
    plan = _plan([_item(hk_task_id="t1")], [off])
    assert plan["updates"][0]["fields"]["enabled"] is True


def test_completed_at() -> None:
    same = {"date": "2026-03-01", "logged": "2026-03-01T08:30:00+01:00"}
    assert tp.completed_at(same, TZ) == "2026-03-01T08:30:00+01:00"
    old = {"date": "2026-02-01", "logged": "2026-03-01T08:30:00+01:00"}
    assert tp.completed_at(old, TZ) == "2026-02-01T12:00:00+01:00"
    # The offset is the one of the date of the service.
    assert tp.completed_at({"date": "2026-07-01"}, TZ) == "2026-07-01T12:00:00+02:00"


def test_a_new_job_gets_a_task() -> None:
    plan = _plan([_item()], [])
    (add,) = plan["adds"]
    assert add["item_id"] == "i"
    fields = add["fields"]
    assert fields["sensor"]["baseline"] == 1000.0
    assert fields["source"] == {
        "car_keeper": {"car_id": "c", "item_id": "i", "device_id": "dev"}
    }
    assert fields["managed_by"]["locked_fields"] == list(tp.TASK_LOCKED_FIELDS)
    floating = _plan([_item(interval_distance=None)], [])["adds"][0]["fields"]
    assert floating["last_completed"] == "2026-01-01T12:00:00+01:00"
    assert "sensor" not in floating
    no_reading = _item(start={"date": "2026-01-01", "reading": None})
    assert "baseline" not in _plan([no_reading], [])["adds"][0]["fields"]["sensor"]
    no_date = _item(interval_distance=None, start={"date": None, "reading": None})
    assert "last_completed" not in _plan([no_date], [])["adds"][0]["fields"]


def test_binds_forgets_and_deletes() -> None:
    task = _ours("t1", sensor={"baseline": 1000.0})
    want = _want(_item(), entity="sensor.civic_odometer")
    task.update({k: v for k, v in want.items() if k != "sensor"})
    task["sensor"] = {**want["sensor"], "baseline": 1000.0}
    plan = _plan([_item()], [task])
    assert plan["binds"] == [{"item_id": "i", "task_id": "t1"}]
    assert plan["updates"] == plan["meters"] == plan["adds"] == []
    assert _plan([_item(hk_task_id="t1")], [task])["binds"] == []
    forgotten = _plan([_item(hk_task_id="t9")], [])
    assert forgotten["forgets"] == [{"item_id": "i"}] and forgotten["adds"] == []
    others = [
        {"id": "x", "managed_by": {"integration": "other"}},
        {"id": "y"},
        _ours("t2", item_id="gone"),
        _ours("t3"),
        _ours("t4", item_id=None),
    ]
    plan = _plan([_item(hk_task_id="t1")], [task, *others])
    assert plan["deletes"] == [{"task_id": "t2"}, {"task_id": "t4"}, {"task_id": "t3"}]
    # The job knows its task, also when the list has another one first.
    plan = _plan([_item(hk_task_id="t1")], [_ours("t3"), task])
    assert plan["deletes"] == [{"task_id": "t3"}] and not plan["binds"]
    for change in ({"add_task": False}, {"enabled": False}):
        off = _plan([_item(hk_task_id="t1", **change)], [task])
        stop = {"task_id": "t1", "fields": {"enabled": False}}
        assert off["updates"] == [stop] and not off["deletes"]
        task["enabled"] = False
        assert not any(_plan([_item(hk_task_id="t1", **change)], [task]).values())
        # A task that is gone is not a wish of the user: the job has none now.
        gone = _plan([_item(hk_task_id="t1", **change)], [])
        assert gone["unlinks"] == [{"item_id": "i"}] and not gone["forgets"]
        on = _plan([_item(hk_task_id="t1")], [task])
        assert on["updates"] == [{"task_id": "t1", "fields": {"enabled": True}}]
        task["enabled"] = True
    orphan_car = _plan([_item(car_id="none")], [])
    assert not any(orphan_car.values())


def _linked(**sensor):
    want = _want(_item(), entity="sensor.civic_odometer")
    task = _ours("t1", **{k: v for k, v in want.items() if k != "sensor"})
    task["sensor"] = {**want["sensor"], "baseline": 1000.0, **sensor}
    return task


def test_updates_and_meters() -> None:
    renamed = _plan([_item(hk_task_id="t1", name="Oil 2")], [_linked()])
    assert renamed["updates"] == [{"task_id": "t1", "fields": {"name": "Oil 2"}}]
    retarget = _plan([_item(hk_task_id="t1", interval_distance=10000)], [_linked()])
    (step,) = retarget["updates"]
    want = _want(_item(interval_distance=10000), entity="sensor.civic_odometer")
    assert step["fields"] == {"sensor": {**want["sensor"], "baseline": 1000.0}}
    assert retarget["meters"] == []
    both = _plan([_item(hk_task_id="t1")], [_linked(target=1.0, baseline=500.0)])
    assert both["updates"][0]["fields"]["sensor"]["baseline"] == 1000.0
    assert both["meters"] == []
    meter = _plan([_item(hk_task_id="t1")], [_linked(baseline=500.0)])
    assert meter["meters"] == [{"task_id": "t1", "baseline": 1000.0}]
    broken = _ours("t1", name="Oil", device_id="dev", recurrence_type="sensor")
    assert "sensor" in _plan([_item(hk_task_id="t1")], [broken])["updates"][0]["fields"]
    floating = _item(hk_task_id="t1", interval_distance=None)
    switch = _plan([floating], [_linked()])["updates"][0]["fields"]
    assert switch == {"recurrence_type": "floating", "interval": 12, "unit": "months"}
    no_reading = _item(hk_task_id="t1", start={"date": "2026-01-01", "reading": None})
    assert _plan([no_reading], [_linked(baseline=5.0)])["meters"] == []
    (step,) = _plan([no_reading], [_linked(mode="threshold")])["updates"]
    assert "baseline" not in step["fields"]["sensor"]


def _old(**kw):
    """A due task of version 0.1.0b1: the binding has no attribute."""
    task = {**_linked(), "next_due": "2026-06-01T08:00:00+00:00", **kw}
    task["sensor"] = {
        k: v for k, v in (task["sensor"] or {}).items() if k != "attribute"
    }
    return task


def test_due_by_mistake() -> None:
    # The start is 1000 and the interval 15000, so Home Keeper opens it at 16000.
    assert tp.due_by_mistake(_old(), 16000.0)
    assert not tp.due_by_mistake(_old(), 15999.9)
    assert not tp.due_by_mistake(_old(), None)
    assert not tp.due_by_mistake(_old(next_due=None), 16000.0)
    assert not tp.due_by_mistake(_old(recurrence_type="floating"), 16000.0)
    assert not tp.due_by_mistake(_old(sensor=None), 16000.0)
    for key in ("baseline", "target"):
        broken = _old()
        del broken["sensor"][key]
        assert not tp.due_by_mistake(broken, 16000.0)
    now = {**_linked(), "next_due": "2026-06-01T08:00:00+00:00"}
    assert not tp.due_by_mistake(now, 16000.0)


def test_old_baseline() -> None:
    old = _old()
    old["sensor"]["baseline"] = 48280.32
    # 48280.32 km is 30000 mi. The odometer is at 50000 mi, and shows 80467.2 km.
    assert tp.old_baseline(old, 50000.0, 80467.2, "mi") == 30000.0
    assert tp.old_baseline(old, None, 80467.2, "mi") is None
    assert tp.old_baseline(old, 50000.0, None, "mi") is None
    assert tp.old_baseline(old, 0.0, 0.0, "mi") is None
    assert tp.old_baseline(_linked(), 50000.0, 80467.2, "km") is None
    assert tp.old_baseline(_old(sensor=None), 50000.0, 80467.2, "mi") is None


def test_a_job_with_no_start_reading_keeps_its_baseline_and_its_due_date() -> None:
    item = _item(hk_task_id="t1", start={"date": "2026-01-01", "reading": None})
    old = _old()
    state = {
        "cars": {"c": {**CAR, "odometer": {"value": 20000.0}}},
        "items": {"i": item},
        "services": {},
    }
    plan = tp.plan_tasks(
        state,
        [old],
        entity_ids={"c": "sensor.civic_odometer"},
        device_ids={"c": "dev"},
        date_limits={},
        shown={"c": 40000.0},
        overdue=set(),
        entry_id=ENTRY,
        tz=TZ,
    )
    (step,) = plan["updates"]
    assert set(step["fields"]) == {"sensor"}
    assert step["fields"]["sensor"]["baseline"] == 500.0


def test_a_task_that_is_due_by_mistake_is_closed_with_no_completion() -> None:
    item = _item(hk_task_id="t1")
    want = _want(item, entity="sensor.civic_odometer")
    bind = {**want["sensor"], "baseline": 1000.0}
    plan = _plan([item], [_old()], shown={"c": 16000.0})
    assert plan["updates"] == [
        {"task_id": "t1", "fields": {"recurrence_type": "use"}},
        {"task_id": "t1", "fields": {"recurrence_type": "sensor", "sensor": bind}},
    ]
    assert not any(steps for key, steps in plan.items() if key != "updates")
    only_bind = [{"task_id": "t1", "fields": {"sensor": bind}}]
    due = _plan([item], [_old()], shown={"c": 16000.0}, overdue={"i"})
    assert due["updates"] == only_bind
    assert _plan([item], [_old()], shown={"c": 2000.0})["updates"] == only_bind
    assert _plan([item], [_old()])["updates"] == only_bind


def test_consumables() -> None:
    parts = [{"asset_id": "a", "part_id": "p", "quantity": 1}]
    plan = _plan([_item(hk_task_id="t1", parts=parts)], [_linked()])
    assert plan["consumables"] == [{"task_id": "t1", "parts": parts}]
    linked = _linked()
    linked["source"]["parts"] = [{"asset_id": "a", "part_id": "p"}]
    assert _plan([_item(hk_task_id="t1", parts=parts)], [linked])["consumables"] == []
    two = [{"asset_id": "a", "part_id": "p", "quantity": 2}]
    assert _plan([_item(hk_task_id="t1", parts=two)], [linked])["consumables"]
    clear = _plan([_item(hk_task_id="t1")], [linked])
    assert clear["consumables"] == [{"task_id": "t1", "parts": []}]


def _service(**kw):
    base = {
        "car_id": "c",
        "date": "2026-03-01",
        "logged": "2026-03-01T09:00:00+02:00",
        "reading": 16000.0,
        "items": ["i", "j"],
        "cost": 80.0,
        "notes": "",
        "who": None,
        "hk_completions": {},
    }
    return {**base, **kw}


def test_a_due_date_compares_by_the_date() -> None:
    item = _item(kind="date", interval_distance=None, hk_task_id="t1")
    task = _ours(
        "t1",
        name="Oil",
        device_id="dev",
        recurrence_type="one-off",
        due="2027-03-01T00:00:00-05:00",
    )
    limits = {"i": "2027-03-01"}
    assert not any(_plan([item], [task], date_limits=limits).values())
    moved = _plan([item], [task], date_limits={"i": "2028-03-01"})
    assert moved["arms"] == [{"task_id": "t1", "fields": {"due": "2028-03-01"}}]
    assert moved["updates"] == []


def _floating(**kw):
    """The second job, by time only, and its task."""
    item = _item(id="j", name="Wipers", interval_distance=None, hk_task_id="t2")
    fields = {
        k: v
        for k, v in _want(item).items()
        if k in ("name", "device_id", "enabled", "recurrence_type", "interval", "unit")
    }
    return item, _ours("t2", item_id="j", **fields, **kw)


def _seen(**kw):
    keys = ("date", "reading", "items", "notes", "who", "cost")
    service = _service(**kw)
    return {k: service[k] for k in keys}


def test_completions() -> None:
    wipers, task = _floating()
    values = {"who": "person.ann", "notes": "Full service"}
    plan = _plan(
        [_item(hk_task_id="t1"), wipers], [_linked(), task], {"s": _service(**values)}
    )
    shared = {
        "completed_at": "2026-03-01T09:00:00+02:00",
        "who": "person.ann",
        "note": "Full service",
    }
    first = {
        "service_id": "s",
        "item_id": "i",
        "task_id": "t1",
        "seen": _seen(**values),
    }
    assert plan["completes"] == [
        {
            **first,
            "fields": {"task_id": "t1", "cost": 80.0, "reading": 16000.0, **shared},
            "completion": {"task_id": "t1", "ts": shared["completed_at"]},
        },
        {
            **first,
            "item_id": "j",
            "task_id": "t2",
            "fields": {"task_id": "t2", **shared},
            "completion": {"task_id": "t2", "ts": shared["completed_at"]},
        },
    ]
    assert not any(steps for kind, steps in plan.items() if kind != "completes")
    done = {"i": {"task_id": "t1", "ts": "x"}}
    later = _plan(
        [_item(hk_task_id="t1"), wipers],
        [_linked(), task],
        {"s": _service(hk_completions=done, who="Ann", cost=None)},
    )
    assert [c["item_id"] for c in later["completes"]] == ["j"]
    assert "who" not in later["completes"][0]["fields"]
    assert "cost" not in later["completes"][0]["fields"]
    stale = {"i": {"task_id": "t-old", "ts": "x"}}
    again = _plan(
        [_item(hk_task_id="t1")], [_linked()], {"s": _service(hk_completions=stale)}
    )
    assert [c["item_id"] for c in again["completes"]] == ["i"]


def test_completions_run_in_date_order() -> None:
    services = {
        "b": _service(
            date="2026-01-03", items=["i"], logged="2026-01-03T08:00:00+02:00"
        ),
        "a": _service(
            date="2026-02-01", items=["i"], logged="2026-02-01T08:00:00+02:00"
        ),
    }
    plan = _plan([_item(hk_task_id="t1")], [_linked()], services)
    assert [c["service_id"] for c in plan["completes"]] == ["b", "a"]
    # With no reading, the completion gets the one that the job counts from.
    no_reading = {"s": _service(items=["i"], reading=None)}
    plan = _plan([_item(hk_task_id="t1")], [_linked()], no_reading)
    assert plan["completes"][0]["fields"]["reading"] == 1000.0
    assert "edit" not in plan["completes"][0]["completion"]
    unknown = _item(hk_task_id="t1", start={"date": None, "reading": None})
    plan = _plan([unknown], [_linked()], no_reading)
    assert "reading" not in plan["completes"][0]["fields"]
    # Home Keeper writes the odometer of now, so the next plan takes it out.
    assert plan["completes"][0]["completion"]["edit"] is True
    wipers, task = _floating()
    only = {"s": _service(items=["j"], reading=None)}
    (step,) = _plan([wipers], [task], only)["completes"]
    assert "edit" not in step["completion"]


def test_service_from_completion() -> None:
    item = {"id": "i"}
    assert tp.service_from_completion(
        {
            "completed_at": "2026-03-01T18:00:00+00:00",
            "reading": 42000,
            "cost": 12.5,
            "note": "Done",
            "who": "person.ann",
        },
        item,
        TZ,
    ) == {
        "items": ["i"],
        "date": "2026-03-01",
        "reading": 42000,
        "cost": 12.5,
        "notes": "Done",
        "who": "person.ann",
    }
    assert tp.service_from_completion({"reading": "x", "cost": None}, item, TZ) == {
        "items": ["i"],
        "date": None,
    }


def test_each_sensor_key_counts() -> None:
    want = _want(_item())["sensor"]
    assert not tp._sensor_differs({**want, "baseline": 5.0}, want)
    assert tp._sensor_differs(None, want)
    assert tp._sensor_differs("sensor", want)
    for key, other in (
        ("entity_id", "sensor.other"),
        ("attribute", None),
        ("mode", "threshold"),
        ("target", 1.0),
        ("unit", "mi"),
        ("also_every", {"interval": 6, "unit": "months"}),
        ("combinator", "all"),
    ):
        assert tp._sensor_differs({**want, key: other}, want), key


def test_a_completion_that_home_keeper_has_is_only_recorded() -> None:
    task = _linked()
    task["completions"] = [{"ts": "2026-03-01T09:00:00+02:00"}, "bad"]
    plan = _plan([_item(hk_task_id="t1")], [task], {"s": _service(items=["i"])})
    assert plan["completes"] == []
    assert plan["records"] == [
        {
            "service_id": "s",
            "item_id": "i",
            "task_id": "t1",
            "seen": _seen(items=["i"]),
            # The next plan compares the fields of the completion.
            "completion": {
                "task_id": "t1",
                "ts": "2026-03-01T09:00:00+02:00",
                "edit": True,
            },
        }
    ]


def test_instant() -> None:
    assert tp.instant("2026-03-01T09:00:00+02:00") == "2026-03-01T07:00:00+00:00"
    assert tp.instant("2026-03-01T07:00:00Z") == "2026-03-01T07:00:00+00:00"
    assert tp.instant("2026-03-01T07:00:00") == "2026-03-01T07:00:00"
    assert tp.instant("soon") == "soon"
    assert tp.instant(None) == "None"


def test_a_completion_in_another_spelling_is_recorded_with_the_home_keeper_time() -> (
    None
):
    task = _linked()
    task["completions"] = [{"ts": "2026-03-01T07:00:00+00:00"}]
    plan = _plan([_item(hk_task_id="t1")], [task], {"s": _service(items=["i"])})
    assert plan["completes"] == []
    assert plan["records"][0]["completion"]["ts"] == "2026-03-01T07:00:00+00:00"


def test_2_services_of_1_job_get_2_completion_times() -> None:
    services = {
        "a": _service(items=["i"]),
        "b": _service(items=["i"]),
        "c": _service(
            items=["i"],
            hk_completions={"i": {"task_id": "t1", "ts": "2026-03-01T09:00:02+02:00"}},
        ),
    }
    plan = _plan([_item(hk_task_id="t1")], [_linked()], services)
    times = [c["fields"]["completed_at"] for c in plan["completes"]]
    assert times == ["2026-03-01T09:00:00+02:00", "2026-03-01T09:00:01+02:00"]
    held = {"i": {"task_id": "t1", "ts": "2026-03-01T09:00:00+02:00"}}
    later = _plan(
        [_item(hk_task_id="t1")],
        [_linked()],
        {"a": _service(items=["i"], hk_completions=held), "b": _service(items=["i"])},
    )
    assert [c["fields"]["completed_at"] for c in later["completes"]] == [
        "2026-03-01T09:00:01+02:00"
    ]


def test_a_lost_completion_is_found_only_in_its_window() -> None:
    start = dt.datetime.fromisoformat("2026-03-01T09:00:00+02:00")
    hk = {
        tp.instant(ts): ts
        for ts in (
            "2026-03-01T06:59:59+00:00",
            "2026-03-01T07:01:00+00:00",
            "2026-03-01T07:01:01+00:00",
            "nope",
            "2026-03-01T07:00:30",
        )
    }
    assert tp._lost_completion(start, hk, {}) == "2026-03-01T07:01:00+00:00"
    taken = {tp.instant("2026-03-01T07:01:00+00:00"): ("s", "i")}
    assert tp._lost_completion(start, hk, taken) is None
    assert tp._lost_completion(start, {}, {}) is None
