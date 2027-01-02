"""Unit tests for the rules of 1 pass: the order, the calls and the events.

``test_reconcile_stateful.py`` runs the same rules against a model of Home Keeper. These
tests name the exact call for each step.
"""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import ex.sync_steps as steps
import ex.task_plan as tp
import pytest

TZ = ZoneInfo("Europe/Paris")
TS = "2026-03-01T09:00:00+01:00"
NEW = "2026-03-04T09:00:00+01:00"
IDS = {"service_id": "s", "item_id": "i", "task_id": "t", "seen": {"cost": 1}}
ORIGIN = {"origin": "car_keeper"}


# ── The order ────────────────────────────────────────────────────────────────


def _text(kind, step):
    return f"{kind} {step.get('task_id')} {step.get('n', '')}"


def _run(log, plan, *bad):
    """Run *plan*. The steps of *bad* fail. The reply has the steps that ran."""
    ran = []
    for kind, step, text in log.run(plan, _text):
        ran.append(text.strip())
        if text.strip() in bad:
            log.broke(kind, step, text, "down")
    return ran


@pytest.mark.parametrize(("kind", "first"), steps.NEEDS.items())
def test_a_step_waits_for_the_one_that_it_needs(kind, first) -> None:
    plan = {
        first: [{"task_id": "t"}, {"task_id": "u"}],
        kind: [{"task_id": "t", "n": 1}, {"task_id": "t", "n": 2}, {"task_id": "u"}],
        "meters": [{"task_id": "t"}],
    }
    log = steps.StepLog()
    ran = _run(log, plan, f"{first} t")
    assert ran == [f"{first} t", f"{first} u", f"{kind} u", "meters t"]
    assert log.failed == {f"{first} t ": "down"}
    # The next plan of the pass has the same steps. The step that waits still waits.
    again = {first: [{"task_id": "t"}], kind: [{"task_id": "t", "n": 1}]}
    assert log.is_done(again, _text) and _run(log, again) == []
    assert not log.is_done({**again, "arms": [{"task_id": "t"}]}, _text)
    # Without the first step, the second one runs.
    assert _run(log, {kind: [{"task_id": "t", "n": 1}]}) == [f"{kind} t 1"]
    # The next pass tries all steps again.
    assert _run(steps.StepLog(), again) == [f"{first} t", f"{kind} t 1"]


def test_an_empty_plan_is_done() -> None:
    assert steps.StepLog().is_done({"adds": [], "arms": []}, _text)


def test_a_task_is_stuck_after_a_failed_replay() -> None:
    log = steps.StepLog()
    plan = {k: [{"task_id": k}] for k in ("clears", "replays", "completes")}
    _run(log, plan, "clears clears", "replays replays", "completes completes")
    assert log.stuck == {"clears", "replays"}


def test_completions_wait_for_the_part_links_for_1_hour() -> None:
    now = dt.datetime(2026, 3, 1, 9, tzinfo=TZ)
    plan = {k: [{"task_id": "t"}] for k in ("consumables", "completes")}

    def one_pass(waits, minutes, *bad):
        at = now + dt.timedelta(minutes=minutes)
        log = steps.StepLog(steps.free(waits, at))
        ran = _run(log, plan, *bad)
        return ran, steps.since(waits, log, at)

    ran, waits = one_pass({}, 0, "consumables t")
    assert ran == ["consumables t"] and waits == {"t": now}
    ran, waits = one_pass(waits, 59, "consumables t")
    assert ran == ["consumables t"] and waits == {"t": now}
    ran, waits = one_pass(waits, 60, "consumables t")
    assert ran == ["consumables t", "completes t"] and waits == {"t": now}
    # The links work again, so the next failure starts a new hour.
    ran, waits = one_pass(waits, 61)
    assert ran == ["consumables t", "completes t"] and waits == {}


def test_an_old_completion_waits_for_the_empty_links_with_no_limit() -> None:
    plan = {k: [{"task_id": "t"}] for k in ("clears", "replays")}
    log = steps.StepLog({"t"})
    assert _run(log, plan, "clears t") == ["clears t"] and not log.unlinked


# ── The calls ────────────────────────────────────────────────────────────────


def _actions(kind, step, *, make=steps.task_actions, reply=None):
    """The actions of a step, in a short form."""
    out = []
    actions = make(kind, step)
    try:
        action = next(actions)
        while True:
            if isinstance(action, steps.Call):
                out.append((action.service, action.data))
            else:
                out.append((action.method, *action.args, action.kwargs))
            action = actions.send(reply)
    except StopIteration:
        return out


def _held(**completion):
    return (
        "set_completion",
        "s",
        "i",
        {"task_id": "t", **completion},
        {"seen": {"cost": 1}},
    )


def test_the_calls_of_the_appliances() -> None:
    def asset(kind, step):
        return _actions(kind, {"asset_id": "a", **step}, make=steps.asset_actions)

    assert asset("adds", {"fields": {"name": "Car"}}) == [
        ("add_asset", {"name": "Car"})
    ]
    assert asset("binds", {"car_id": "c"}) == [
        ("set_bookkeeping", "cars", "c", {"hk_asset_id": "a"})
    ]
    step = {"fields": {"name": "Car", "model": "X"}}
    assert asset("updates", step) == [
        ("update_managed_asset", {"asset_id": "a", "name": "Car"}),
        ("update_asset", {"asset_id": "a", "model": "X"}),
    ]
    assert step == {"fields": {"name": "Car", "model": "X"}}
    assert asset("updates", {"fields": {"model": "X"}}) == [
        ("update_asset", {"asset_id": "a", "model": "X"})
    ]
    assert asset("updates", {"fields": {"name": "Car"}}) == [
        ("update_managed_asset", {"asset_id": "a", "name": "Car"})
    ]
    assert asset("releases", {}) == [
        ("update_asset", {"asset_id": "a", "managed_by": None})
    ]


def test_a_new_task_is_linked_with_the_id_of_the_reply() -> None:
    step = {"item_id": "i", "fields": {"name": "Oil"}}
    assert _actions("adds", step, reply={"task_id": "new"}) == [
        ("add_task", {"name": "Oil"}),
        ("set_bookkeeping", "items", "i", {"hk_task_id": "new"}),
    ]
    call = next(steps.task_actions("adds", step))
    assert call.response is True
    assert next(steps.task_actions("meters", {"task_id": "t"})).response is False


@pytest.mark.parametrize(
    ("kind", "step", "expected"),
    [
        ("deletes", {"task_id": "t"}, ("delete_task", {"task_id": "t", "force": True})),
        ("unlinks", {"item_id": "i"}, ("unlink_task", "i", {})),
        ("forgets", {"item_id": "i"}, ("forget_task", "i", {"origin": "home_keeper"})),
        (
            "binds",
            {"item_id": "i", "task_id": "t"},
            ("set_bookkeeping", "items", "i", {"hk_task_id": "t"}),
        ),
        *(
            (
                kind,
                {"task_id": "t", "fields": {"name": "Oil"}},
                ("update_task", {"task_id": "t", "name": "Oil"}),
            )
            for kind in ("updates", "arms")
        ),
        (
            "marks",
            {"item_id": "i"},
            ("set_bookkeeping", "items", "i", {"hk_due": None}),
        ),
        (
            "unseeds",
            {"task_id": "t", "ts": TS},
            ("delete_completion", {"task_id": "t", "ts": TS, **ORIGIN}),
        ),
        *(
            (
                kind,
                {"task_id": "t", "parts": []},
                ("set_task_consumable", {"task_id": "t", "parts": []}),
            )
            for kind in ("clears", "consumables")
        ),
        (
            "meters",
            {"task_id": "t", "baseline": 5.0},
            ("set_task_meter", {"task_id": "t", "baseline": 5.0}),
        ),
    ],
)
def test_a_step_with_1_action(kind, step, expected) -> None:
    assert _actions(kind, step) == [expected]


def test_each_kind_of_step_has_an_action() -> None:
    step = {
        **IDS,
        "fields": {},
        "completion": {},
        "ts": TS,
        "move_to": None,
        "baseline": 1,
        "until": TS,
        "mark": {},
    }
    for kind in tp.TASK_STEPS:
        assert _actions(kind, step, reply={"task_id": "t"}), kind


@pytest.mark.parametrize("kind", ["replays", "completes"])
def test_a_service_knows_its_completion_before_the_call(kind) -> None:
    fields = {"task_id": "t", "completed_at": TS}
    done = {"task_id": "t", "ts": TS}
    step = {**IDS, "fields": fields, "completion": done, "guess": 7}
    assert _actions(kind, step) == [
        _held(ts=TS, open=True, guess=7),
        ("complete_task", {**fields, **ORIGIN}),
        _held(ts=TS, guess=7),
    ]
    # The start of a job has no service.
    step = {**IDS, "service_id": None, "fields": fields}
    assert _actions(kind, step) == [("complete_task", {**fields, **ORIGIN})]


def test_a_due_date_is_marked_after_its_call() -> None:
    mark = {"task_id": "t", "date": "2026-03-01"}
    step = {"item_id": "i", "task_id": "t", "until": TS, "mark": mark}
    assert _actions("defers", step) == [
        ("set_bookkeeping", "items", "i", {"hk_due": None}),
        ("snooze_task", {"task_id": "t", "until": TS, **ORIGIN}),
        ("set_bookkeeping", "items", "i", {"hk_due": mark}),
    ]


def test_a_record_writes_the_completion() -> None:
    done = {"task_id": "t", "ts": TS, "edit": True}
    assert _actions("records", {**IDS, "completion": done}) == [_held(ts=TS, edit=True)]


def test_an_edit_writes_each_new_time_to_the_service() -> None:
    step = {**IDS, "ts": TS, "move_to": NEW, "fields": {"cost": 5}}
    assert _actions("edits", step) == [
        _held(ts=NEW, edit=True, was=TS),
        ("move_completion", {"task_id": "t", "old_ts": TS, "new_completed_at": NEW}),
        ("update_completion", {"task_id": "t", "ts": NEW, "cost": 5}),
        _held(ts=NEW),
    ]
    # The next pass knows the cost that a failed update leaves in Home Keeper.
    first = _actions("edits", {**step, "old_cost": 80.0})[0]
    assert first == _held(ts=NEW, edit=True, was=TS, old_cost=80.0)
    assert _actions("edits", {**step, "old_cost": None}) == _actions("edits", step)
    same = {**step, "move_to": None}
    assert _actions("edits", same) == [
        ("update_completion", {"task_id": "t", "ts": TS, "cost": 5}),
        _held(ts=TS),
    ]
    # An edit with no field still clears the values of Home Keeper.
    assert _actions("edits", {**same, "fields": {}, "service_id": None}) == [
        ("update_completion", {"task_id": "t", "ts": TS})
    ]
    assert _actions("edits", {**same, "fields": None}) == [_held(ts=TS)]
    old = {**same, "fields": None, "stale": True}
    assert _actions("edits", old) == [_held(ts=TS, stale=True)]


# ── The events ───────────────────────────────────────────────────────────────


STATE = {
    "items": {
        "i": {"id": "i", "start": {"date": "2026-01-01"}},
        "j": {"id": "j", "start": {}},
    },
    "services": {
        "s": {"id": "s", "hk_completions": {"i": {"task_id": "t", "ts": TS}}},
    },
}
START = "2026-01-01T12:00:00+01:00"


def _event(item_id="i", task_id="t", **data):
    source = {"car_keeper": {"item_id": item_id}}
    return {"task_id": task_id, "source": source, "origin": None, **data}


def _completed(events, **data):
    return events.completed(STATE, _event(completed_at=NEW, **data), TZ)


def test_the_job_of_an_event() -> None:
    assert steps.item_id_of(_event()) == "i"
    for source in (None, {}, {"car_keeper": None}, {"car_keeper": {"item_id": 5}}):
        assert steps.item_id_of({"source": source}) is None


def test_a_completion_of_a_user_is_a_new_service() -> None:
    events = steps.Completions()
    assert _completed(events) == ("log", "i", "")
    assert _completed(events, item_id="gone") is None
    assert _completed(events, origin="car_keeper") is None
    assert _completed(events, source={}) is None
    assert _completed(events, origin="other") == ("log", "i", "")


def test_a_move_is_an_undo_and_a_completion() -> None:
    events = steps.Completions()
    assert events.uncompleted(_event(ts=TS)) == ("i", "t", TS)
    assert _completed(events) == ("change", "i", "s")
    assert not events.is_undone("t", TS)
    # The start of a job moves the same way.
    assert events.uncompleted(_event(ts=START)) == ("i", "t", START)
    assert _completed(events) == ("start", "i", "")
    assert not events.is_undone("t", START)
    # An undo of another task is no first half.
    events.uncompleted(_event(task_id="other", ts=TS))
    assert _completed(events) == ("log", "i", "")
    assert events.is_undone("other", TS)


def test_an_undo_and_a_move_of_1_task_at_the_same_time() -> None:
    events = steps.Completions()
    events.uncompleted(_event(ts=START))
    events.uncompleted(_event(ts=TS))
    assert _completed(events) == ("change", "i", "s")
    assert events.is_undone("t", START) and not events.is_undone("t", TS)
    # Each undo is there 1 time.
    assert not events.is_undone("t", START)
    # Nobody knows the completion that moved. It is a new service.
    events.uncompleted(_event(item_id="j", ts="2025-01-01T00:00:00+01:00"))
    assert _completed(events, item_id="j") == ("log", "j", "")


def test_the_events_of_the_sync_are_not_of_a_user() -> None:
    events = steps.Completions()
    assert events.uncompleted(_event(ts=TS, origin="car_keeper")) is None
    assert events.uncompleted({**_event(ts=TS), "source": None}) is None
    step = {"task_id": "t", "ts": TS, "move_to": NEW}
    with events.own("edits", step):
        # Home Keeper can send the time in another zone.
        assert events.is_own(_event(), "2026-03-01T08:00:00+00:00")
        assert events.is_own(_event(), NEW)
        assert not events.is_own(_event(), START)
        assert not events.is_own(_event(task_id="other"), TS)
        assert events.uncompleted(_event(ts=TS)) is None
        assert _completed(events) is None
    assert not events.is_own(_event(), TS) and not events.is_own(_event(), NEW)
    with events.own("completes", step):
        assert not events.is_own(_event(), TS)
    with pytest.raises(ValueError), events.own("edits", {**step, "move_to": None}):
        assert events.is_own(_event(), TS)
        raise ValueError
    assert not events.is_own(_event(), TS)


def test_what_car_keeper_has_for_a_completion() -> None:
    held = steps.Completions.held
    assert held(STATE, "i", "t", TS, TZ) == ("change", "i", "s")
    assert held(STATE, "i", "t", START, TZ) == ("start", "i", "")
    assert held(STATE, "i", "t", NEW, TZ) is None
    assert held(STATE, "gone", "t", START, TZ) is None
