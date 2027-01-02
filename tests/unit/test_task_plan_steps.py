"""Unit tests for the steps of the plan that keep the history, the stock and the dates.

``test_reconcile_stateful.py`` runs the steps against a model of Home Keeper. These
tests name the exact step for each case.
"""

from __future__ import annotations

from zoneinfo import ZoneInfo

import ex.sync_steps as steps
import ex.task_plan as tp
import pytest
from ex.models import CarKeeperError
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
    assert order("updates") < order("defers")
    for step, first in steps.NEEDS.items():
        assert order(first) < order(step)


def test_local_date() -> None:
    assert tp.local_date("2026-03-01T23:30:00+00:00", TZ) == "2026-03-02"
    assert tp.local_date("2026-03-01T23:30:00", TZ) == "2026-03-01"
    assert tp.local_date(None, TZ) is None


# ── The start of a new task ──────────────────────────────────────────────────


def _added(item, services=None, **kw):
    return _plan([item], [], services, **kw)["adds"][0]["fields"]


GIVEN = {"date": "2026-01-01", "reading": 1000.0, "done": True}


def test_a_new_task_has_only_what_somebody_did() -> None:
    wipers, _ = _floating()
    del wipers["hk_task_id"]
    # Nobody did these jobs. A floating task is due at once without the time.
    assert "last_completed" not in _added(_item())
    assert _added(wipers)["last_completed"] == SEED["ts"]
    # The user gave the last service.
    assert _added(_item(start=GIVEN))["last_completed"] == SEED["ts"]
    only_far = _item(start=GIVEN, interval_months=None)
    assert _added(only_far)["last_completed"] == SEED["ts"]
    by_date = _item(
        start=GIVEN, kind="date", interval_distance=None, due_date="2026-09-01"
    )
    fields = _added(by_date, date_limits={"i": "2026-09-01"})
    assert "last_completed" not in fields and fields["due"] == "2026-09-01"


def test_a_new_timed_task_counts_from_the_last_service() -> None:
    done = {"date": "2026-03-01", "reading": 16000.0, "service_id": "s"}
    fields = _added(_item(last_done=done), {"s": _service(items=["i"])})
    assert fields["last_completed"] == TS
    assert fields["sensor"]["baseline"] == 16000.0
    far = _added(
        _item(last_done=done, interval_months=None), {"s": _service(items=["i"])}
    )
    assert "last_completed" not in far
    # The record of the service is gone. Its date is still known.
    assert _added(_item(last_done=done))["last_completed"] == (
        "2026-03-01T12:00:00+01:00"
    )
    # A last service that the user gave is later than the one in the history.
    later = {**GIVEN, "date": "2026-04-01", "reading": 17000.0}
    fields = _added(_item(last_done=done, start=later), {"s": _service(items=["i"])})
    assert fields["last_completed"] == "2026-04-01T12:00:00+02:00"
    assert fields["sensor"]["baseline"] == 17000.0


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
    why = "it is gone in Home Keeper"
    assert tp.missing_parts(state, {("a", "p")}) == [("i", "gone", why)]
    assert tp.missing_parts(state, {("a", "p"), ("a", "gone")}) == []


def _link(part_id, **quantity):
    return {"asset_id": "a", "part_id": part_id, **quantity}


def test_the_part_list_is_one_that_home_keeper_takes() -> None:
    parts = [
        _link("p", quantity=2),
        _link("zero", quantity=0),
        _link("q"),
        _link("p", quantity=0.5),
        _link("q", quantity=None),
        _link("q", quantity=0),
    ]
    item = _item(hk_task_id="t1", parts=parts)
    sent = [_link("p", quantity=2.5), _link("q", quantity=2)]
    (step,) = _plan([item], [_linked()])["consumables"]
    assert step == {"task_id": "t1", "parts": sent}
    task = _linked()
    task["source"] = {**task["source"], "parts": sent}
    assert _plan([item], [task])["consumables"] == []
    assert tp.task_parts({}, None) == []


@pytest.mark.parametrize(
    ("quantities", "sent"),
    [([1.1, 2.2], 3.3), ([0.1234567], 0.123), ([0.0004], None), ([0.0004] * 2, 0.001)],
)
def test_a_part_link_has_the_decimals_of_home_keeper(quantities, sent) -> None:
    item = _item(hk_task_id="t1", parts=[_link("p", quantity=q) for q in quantities])
    task = _linked()
    task["source"] = {**task["source"], "parts": [_link("p", quantity=sent)]}
    if sent is None:
        del task["source"]["parts"]
    assert _plan([item], [task])["consumables"] == []


def test_a_task_takes_20_parts() -> None:
    parts = [_link(f"p{n}", quantity=1) for n in range(22)]
    item = _item(parts=[*parts, _link("zero", quantity=0)])
    keys = {("a", p["part_id"]) for p in item["parts"]}
    assert tp.task_parts(item, keys) == parts[:20]
    # A part that is gone leaves room for another one.
    assert tp.task_parts(item, keys - {("a", "p3")}) == parts[:3] + parts[4:21]
    why = "a task takes at most 20 parts"
    state = {"items": {"i": item}}
    assert tp.missing_parts(state, keys) == [("i", "p20", why), ("i", "p21", why)]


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


def test_no_step_completes_a_job_that_nobody_did() -> None:
    # The start of version 0.1.0b2 has no ``done``.
    assert _steps(_plan([_item(hk_task_id="t1")], [_bare(_linked())])) == {}
    never = _item(hk_task_id="t1", start={**GIVEN, "done": False})
    assert _steps(_plan([never], [_bare(_linked())])) == {}


def test_a_real_last_service_goes_to_a_task_that_does_not_have_it() -> None:
    item = _item(hk_task_id="t1", start=GIVEN)
    step = {"service_id": None, "item_id": "i", "task_id": "t1", "seen": None}
    fields = {"task_id": "t1", "completed_at": SEED["ts"]}
    assert _steps(_plan([item], [_bare(_linked())])) == {
        "replays": [{**step, "fields": {**fields, "reading": 1000.0}}]
    }
    assert _steps(_plan([item], [_linked()])) == {}
    unknown = {**item, "start": {**GIVEN, "reading": None}}
    (only,) = _plan([unknown], [_bare(_linked())])["replays"]
    assert only["fields"] == fields
    # Home Keeper took the odometer of now for it.
    (edit,) = _plan([unknown], [_linked()])["edits"]
    assert (edit["ts"], edit["fields"], edit["service_id"]) == (SEED["ts"], {}, None)
    # The task has the wrong type in this plan, so the next one sends it.
    assert not _plan([item], [_bare(_floating()[1] | {"id": "t1"})])["replays"]
    wipers, task = _floating()
    wipers["start"] = GIVEN
    (only,) = _plan([wipers], [_bare(task)])["replays"]
    assert only["fields"] == {"task_id": "t2", "completed_at": SEED["ts"]}


def test_a_service_of_the_same_day_is_the_real_last_service() -> None:
    ts = "2026-01-01T09:00:00+01:00"
    held = {"i": {"task_id": "t1", "ts": ts}}
    same = _service(date="2026-01-01", items=["i"], hk_completions=held)
    task = _bare(_linked())
    task["completions"].append({"ts": ts, "reading": 16000.0, "cost": 80.0})
    item = _item(hk_task_id="t1", start=GIVEN)
    assert not _plan([item], [task], {"s": same})["replays"]
    # A completion of that day that no service holds says nothing.
    assert _plan([item], [task])["replays"]


def _due_steps(task, limit="2026-07-01", overdue=(), services=None, **changes):
    """The ``marks`` and the ``defers`` of the second job."""
    wipers, _ = _floating()
    plan = _plan(
        [{**wipers, **changes}],
        [task],
        services,
        date_limits={"j": limit},
        overdue=overdue,
    )
    return plan["marks"], plan["defers"]


def test_a_floating_task_with_no_history_gets_the_date_of_its_job() -> None:
    _, task = _floating()
    due_now = {**_bare(task), "next_due": "2026-03-01T09:00:00+01:00"}
    mark = {"task_id": "t2", "date": "2026-07-01"}
    step = {
        "item_id": "j",
        "task_id": "t2",
        "until": "2026-07-01T12:00:00+02:00",
        "mark": mark,
    }
    assert _due_steps(due_now) == ([], [step])
    assert _due_steps(due_now, hk_due=None) == ([], [step])
    # It is sent 1 time. After that, a user can select another date in Home Keeper.
    assert _due_steps(due_now, hk_due=mark) == ([], [])
    # A new date of the job, or a new task, gets its date.
    assert _due_steps(due_now, hk_due={**mark, "date": "2026-06-01"}) == ([], [step])
    assert _due_steps(due_now, hk_due={**mark, "task_id": "t1"}) == ([], [step])
    assert _due_steps(due_now, hk_due=mark, name="Other") == ([], [])
    # A new interval makes the job due now, and Home Keeper drops the date.
    clear = ([{"item_id": "j"}], [])
    assert _due_steps(due_now, limit=None, hk_due=mark, interval_months=4) == clear
    assert _due_steps(due_now, limit=None, interval_months=4) == ([], [])
    # The job is due.
    assert _due_steps(due_now, overdue={"j"}, hk_due=mark) == ([], [])
    assert _due_steps(due_now, limit=None) == ([], [])


def test_a_history_gives_the_due_date_and_ends_the_mark() -> None:
    _, task = _floating()
    bare = _bare(task)
    mark = {"task_id": "t2", "date": "2026-07-01"}
    ended = ([{"item_id": "j"}], [])
    done = {**bare, "completions": [SEED]}
    skipped = {**bare, "skips": [{"ts": "x"}]}
    new = {"s": _service(items=["j"])}
    for task, more in (
        (done, {}),
        (skipped, {}),
        (bare, {"services": new}),
        (bare, {"interval_distance": 5000.0}),
    ):
        assert _due_steps(task, hk_due=mark, **more) == ended
        assert _due_steps(task, **more) == ([], [])


def test_a_user_changes_the_start_in_home_keeper() -> None:
    item = _item(start={"date": "2026-01-01", "reading": 1000.0, "done": False})
    assert tp.is_start(item, SEED["ts"], TZ)
    # The same local time with the offset of an older version, and the same instant.
    assert tp.is_start(item, "2026-01-01T12:00:00+05:00", TZ)
    assert tp.is_start(item, "2026-01-01T11:00:00+00:00", TZ)
    assert not tp.is_start(item, "2026-01-01T12:00:01+01:00", TZ)
    assert not tp.is_start(_item(start={}), SEED["ts"], TZ)
    assert not tp.is_start(item, None, TZ)

    readings = [{"ts": "2025-10-01T08:00:00+02:00", "value": 800.0}]
    known = {"date": "2025-11-01", "reading": 900.0, "car_id": "c"}
    other = {"date": "2025-11-02", "reading": 5.0, "car_id": "other"}
    state = {"readings": {"c": readings}, "services": {"s": known, "o": other}}
    moved = {"completed_at": "2025-12-05T18:00:00+01:00"}
    start = tp.changed_start(state, item, moved, TZ)
    assert start == {
        "date": "2025-12-05",
        "reading": 900.0,
        "done": True,
        "ts": moved["completed_at"],
    }
    changed = {**item, "start": start}
    assert tp.is_start(changed, moved["completed_at"], TZ)
    assert not tp.is_start(changed, "2025-12-05T12:00:00+01:00", TZ)
    # A reading of the user wins. The same day keeps the reading of the job.
    assert tp.changed_start(state, item, {**moved, "reading": 7}, TZ)["reading"] == 7
    same = {"completed_at": "2026-01-01T18:00:00+01:00", "reading": "x"}
    assert tp.changed_start(state, item, same, TZ)["reading"] == 1000.0
    assert tp.changed_start({"services": {}}, item, moved, TZ)["reading"] is None
    bad = tp.changed_start(state, item, {"completed_at": "x"}, TZ)
    assert bad["date"] == "2026-01-01"
    # No service can have such a date, so the start stays as it is.
    for ts in ("0001-01-01T00:00:00+14:00", "9999-12-31T23:00:00-12:00"):
        for zone in (TZ, ZoneInfo("Pacific/Tongatapu"), ZoneInfo("Etc/GMT+12")):
            with pytest.raises(CarKeeperError) as info:
                tp.changed_start(state, item, {"completed_at": ts}, zone)
            assert info.value.key == "out_of_range"
            assert tp.instant(ts) == ts
    assert tp.undone_start(changed) == {
        "date": "2025-12-05",
        "reading": 900.0,
        "done": False,
    }


def test_a_call_with_no_reply_is_found_again() -> None:
    item = _item(hk_task_id="t1", interval_months=None)
    ts = "2026-03-01T09:00:03+02:00"
    there = {**_linked(), "completions": [{"ts": ts, "reading": 16000.0}]}
    mine = {"task_id": "t1", "ts": ts, "open": True}
    service = _service(items=["i"], hk_completions={"i": mine})
    plan = _plan([item], [there], {"s": service})
    assert [r["completion"]["ts"] for r in plan["records"]] == [ts]
    assert not plan["completes"]
    # The call did not work.
    plan = _plan([item], [_bare(there)], {"s": service})
    assert len(plan["completes"]) == 1 and not plan["records"] and not plan["edits"]
    # A move with no reply: the completion is still at its old time.
    new = "2026-03-01T10:00:00+02:00"
    mine = {"task_id": "t1", "ts": new, "was": ts, "edit": True}
    service = _service(items=["i"], cost=None, hk_completions={"i": mine})
    (edit,) = _plan([item], [there], {"s": service})["edits"]
    assert edit["ts"] == ts and edit["fields"] is None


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
    # A real last service stays.
    del services["new"], task["completions"][-1]
    given = _item(hk_task_id="t1", start=GIVEN)
    assert _plan([given], [task], services)["unseeds"] == []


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
        "old_cost": None,
        "seen": _seen(items=["i"]),
    }
    (gone,), _ = _edited(None)
    assert gone == same
    (moved,), _ = _edited(SAME, date="2026-02-01")
    assert moved["move_to"] == "2026-02-01T12:00:00+01:00" and not moved["fields"]


def test_a_start_keeps_what_a_user_wrote_in_it() -> None:
    wrote = {"cost": 9.0, "note": "Own", "who": "person.ann", "photo": "p.jpg"}
    task = _linked(baseline=621.4)
    task["completions"] = [{**SEED, **wrote}]
    start = {"date": "2026-01-01", "reading": 621.4}
    (step,) = _plan([_item(hk_task_id="t1", start=start)], [task])["edits"]
    assert step["fields"] == {**wrote, "reading": 621.4}
    given = {**start, "reading": None, "done": True}
    (step,) = _plan([_item(hk_task_id="t1", start=given)], [task])["edits"]
    assert step["fields"] == wrote


@pytest.mark.parametrize(
    ("have", "old", "sent"),
    [
        # The cost of a user stays. The one of the service, or its old one, goes.
        (55.0, None, {"cost": 55.0}),
        (55.0, 70.0, {"cost": 55.0}),
        (80.0, None, {}),
        (70.0, 70.0, {}),
        (None, 70.0, {}),
    ],
)
def test_the_cost_of_the_second_job(have, old, sent) -> None:
    wipers, task = _floating()
    done = {"task_id": "t2", "ts": TS, "edit": True, "old_cost": old}
    first = {"task_id": "t1", "ts": TS}
    task["completions"] = [{"ts": TS, "cost": have}]
    oil = _linked()
    oil["completions"].append({"ts": TS, **SAME})
    service = _service(
        items=["i", "j"], notes="New", hk_completions={"i": first, "j": done}
    )
    plan = _plan([_item(hk_task_id="t1"), wipers], [oil, task], {"s": service})
    (step,) = [s for s in plan["edits"] if s["item_id"] == "j"]
    assert step["fields"] == {"note": "New", **sent} and step["old_cost"] == old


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


def test_an_old_reading_waits_for_a_usage_task() -> None:
    wipers, task = _floating()
    done = {"task_id": "t2", "ts": TS, "edit": True}

    def edits(tasks, **kw):
        service = _service(items=["j"], cost=None, **kw)
        item = {**wipers, **({"interval_distance": 5000} if "sensor" in tasks else {})}
        return _plan([item], [tasks], {"s": service})["edits"]

    there = {**task, "completions": [{"ts": TS, "reading": 15000.0}]}
    (edit,) = edits(there, hk_completions={"j": done})
    assert edit["stale"] is True and edit["fields"] is None
    (edit,) = edits(there, reading=15000.0, hk_completions={"j": done})
    assert "stale" not in edit
    bare = {**there, "completions": [{"ts": TS}]}
    (edit,) = edits(bare, hk_completions={"j": done})
    assert "stale" not in edit
    # It waits while the task has no meter, and a change of the user keeps the mark.
    stale = {"task_id": "t2", "ts": TS, "stale": True}
    assert edits(there, hk_completions={"j": stale}) == []
    usage = {**_linked(), **{k: there[k] for k in ("id", "source", "completions")}}
    (edit,) = edits(usage, hk_completions={"j": stale})
    assert edit["fields"] == {"reading": 16000.0} and "stale" not in edit
    data = {"task_id": "t2", "completed_at": TS}
    changed = tp.changed_completion({"hk_completions": {"j": stale}}, wipers, data)
    assert changed == stale
