"""State machine test (d): the reconcile of Car Keeper with Home Keeper.

The model has 2 cars, their jobs and service records, and a Home Keeper
(``tests/fakes/home_keeper_model.py``), which refuses and counts as the real one does.
The rules change either side: an admin adds, edits, turns off and deletes jobs, and
renames, converts and deletes a car. A user logs, edits and deletes services. A Home
Keeper user completes, moves, edits, undoes and skips. A part goes, and time passes, up
to some years. Each change of the document is the one of the store (``document.py``).
After each rule, the sync runs the plans of ``task_plan.py`` and the rules of
``sync_steps.py``, as ``hk_sync.py`` does, until a plan is empty. The events of Home
Keeper go through ``sync_steps.Completions``. A rule can make some Home Keeper calls or
store writes fail for 1 pass, before or after they work. Then a good pass follows, or
the next rule meets the half-done state.

The rules that must be true after a pass with no error are in
``tests/fakes/sync_invariants.py``. Here are the ones that need the past:

- The sync settles in a small number of rounds.
- A job loses ``add_task`` only when the user deleted its task in Home Keeper.
- A move or an edit in Home Keeper never changes the shop of a service.
- The parts of all completions and the stock add up to the first stock.
- A new service takes the parts of its job.
- Home Keeper never says that somebody did a job when nobody did.
- A move of the completion for a start logs no service.
- What a Home Keeper user wrote in a completion for a start stays there, and so does a
  cost that the user gave to the second job of a service.
- A due date that a Home Keeper user selected stays until the job gets another date.
- Part links that Home Keeper refuses hold the services of their job for 1 hour at most.
"""

from __future__ import annotations

import copy
import datetime as dt
import itertools
from zoneinfo import ZoneInfo

import ex.document as document
import ex.history as history
import ex.models as models
import ex.projections as projections
import ex.readings as readings
import ex.schedule as schedule
import ex.sync_steps as sync_steps
import ex.task_plan as tp
import sync_invariants
from home_keeper_model import HomeKeeperModel, Refused
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule
from stateful import STATEFUL

CARS = ("car", "van")
ENTITIES = {c: f"sensor.{c}_odometer" for c in CARS}
DEVICES = {c: f"device-{c}" for c in CARS}
#: A place that is no step of a plan: the queue of undos.
UNDO = "undo"
ENTRY = "entry"
TZ = ZoneInfo("America/Los_Angeles")
STOCK = 1000
MAX_ROUNDS = 8
PARTS = ("filter", "oil")
#: 1.1 and 2.2 of 1 part have no exact sum, and Home Keeper rounds 0.0004 to 0.
QUANTITIES = (0, 0.0004, 1.1, 2.2, 2)
ITEM_KINDS = st.sampled_from(
    [
        {"interval_distance": 5000},
        {"interval_distance": 10000, "interval_months": 12},
        {"interval_months": 6},
        {"interval_months": 1},
        {"kind": "date", "due_date": "2026-09-01", "interval_months": 12},
        {"kind": "date", "due_date": "2026-09-01"},
    ]
)
LIMITS = {"interval_distance", "interval_months"}
#: The actions of the sync that can fail: the Home Keeper calls and a store write.
PLACES = (
    UNDO,
    "add_task",
    "update_task",
    "delete_task",
    "snooze_task",
    "set_task_consumable",
    "set_task_meter",
    "complete_task",
    "move_completion",
    "update_completion",
    "delete_completion",
    "set_completion",
)
NOTES = st.sampled_from(["", "Full service", "Old filter was dirty"])


class ReconcileMachine(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self.now = dt.datetime(2026, 1, 5, 9, tzinfo=TZ)
        self.hk = HomeKeeperModel(
            lambda: self.now,
            read=lambda entity, attribute: self._read(entity),
            fire=self._heard,
        )
        self.completions = sync_steps.Completions()
        #: What the sync does for the events of this turn.
        self.todo: list[tuple] = []
        self.is_in_pass = False
        self.state = models.empty_state()
        for car_id in CARS:
            self.state["cars"][car_id] = models.build_car(
                {"name": car_id.title(), "odometer": 10000},
                car_id=car_id,
                today=self.today,
                default_unit="km",
            )
        for car_id in CARS:
            self.drive(car_id, 0)
        self.ids = itertools.count()
        self.rounds = 0
        self.wanted: dict[str, bool] = {}
        #: The jobs that lost their task in a pass with an error.
        self.unsure: set[str] = set()
        self.shops: dict[str, str] = {}
        self.refuse: set[str] = set()
        #: True when a refused action works, and only its reply does not come.
        self.is_late = False
        #: True after a pass with an error that no good pass followed.
        self.is_half_done = False
        self.stop_after = False
        #: ``is_strict`` of ``sync_invariants.check``.
        self.is_strict = True
        #: The parts that were away.
        self.away: dict[tuple[str, str], dict] = {}
        #: Home Keeper gives nothing back to a part that is away.
        self.had_all_parts = True
        self.steps = sync_steps.StepLog()
        #: The tasks that do not take their part links, and since when.
        self.unlinked: dict[str, dt.datetime] = {}
        #: What a user wrote in the completion for a start, by task.
        self.written: dict[str, dict] = {}
        #: The due date that a user selected, and the mark of the job then, by task.
        self.chosen: dict[str, tuple[str, dict]] = {}
        #: The first completion of each task, for a start: no step sent it.
        self.seeds: dict[str, str] = {}
        #: The parts that deleted tasks took.
        self.gone = 0.0
        self.sync()
        for asset in self.hk.assets.values():
            # The user adds the parts to the appliance of the car.
            asset["parts"] = [{"id": p, "stock": STOCK} for p in PARTS]

    # ── Help ─────────────────────────────────────────────────────────────────

    def _read(self, entity: str) -> float:
        return next(self.odometer(c) for c in CARS if ENTITIES[c] == entity)

    def odometer(self, car_id: str) -> float:
        return self.state["cars"][car_id]["odometer"]["value"]

    @property
    def today(self) -> str:
        return self.now.date().isoformat()

    def drive(self, car_id: str, distance: int) -> None:
        outcome = readings.typed(
            self.state["cars"][car_id]["odometer"],
            self.odometer(car_id) + distance,
            self.now.isoformat(),
        )
        document.write_reading(self.state, car_id, outcome, origin=None)

    def _draw_items(self, data, car_id: str) -> list[str]:
        mine = [i for i, r in self.state["items"].items() if r["car_id"] == car_id]
        return data.draw(
            st.lists(st.sampled_from(sorted(mine)), min_size=1, unique=True)
        )

    def _draw(self, data, rows: dict) -> str:
        return data.draw(st.sampled_from(sorted(rows)))

    def _completions(self) -> list[tuple[str, str]]:
        return [
            (done["task_id"], done["ts"])
            for _, service in sorted(self.state["services"].items())
            for _, done in sorted(service["hk_completions"].items())
            if done["task_id"] in self.hk.tasks
        ]

    def _log(self, car_id: str, data: dict) -> dict:
        service_id = f"s{next(self.ids)}"
        document.log_service(
            self.state,
            car_id,
            data,
            service_id=service_id,
            today=self.today,
            now=self.now.isoformat(),
        )
        service = self.state["services"][service_id]
        self.shops[service_id] = service["shop"]
        return service

    def _change_service(self, service_id: str, data: dict) -> None:
        document.update_service(self.state, service_id, data, today=self.today)

    # ── Car Keeper side ──────────────────────────────────────────────────────

    @rule(
        data=st.data(),
        kind=ITEM_KINDS,
        add_task=st.booleans(),
        parts=st.lists(
            st.tuples(st.sampled_from(PARTS), st.sampled_from(QUANTITIES)), max_size=3
        ),
        start=st.sampled_from([None, "2025-11-20"]),
        known=st.booleans(),
    )
    def add_item(self, data, kind, add_task, parts, start, known) -> None:
        car = self.state["cars"][self._draw(data, self.state["cars"])]
        item = models.build_item(
            {
                "name": f"Job {len(self.state['items'])}",
                "add_task": add_task,
                "parts": [
                    {"asset_id": car["hk_asset_id"], "part_id": p, "quantity": n}
                    for p, n in parts
                ],
                "last_date": start,
                **kind,
            },
            item_id=f"i{next(self.ids)}",
            car=car,
            today=self.today,
            readings=self.state["readings"][car["id"]],
            services=[
                s for s in self.state["services"].values() if s["car_id"] == car["id"]
            ],
        )
        if not known:
            item["start"]["reading"] = None
        self.state["items"][item["id"]] = item
        self.wanted[item["id"]] = add_task
        self.sync()

    @precondition(lambda self: self.state["items"])
    @rule(
        data=st.data(),
        change=st.sampled_from(
            [
                {"add_task": True},
                {"add_task": False},
                {"enabled": False},
                {"enabled": True},
                {"name": "Renamed"},
                {"interval_months": 3},
                {"interval_distance": 7500},
                {"parts": []},
            ]
        ),
    )
    def edit_item(self, data, change) -> None:
        item_id = self._draw(data, self.state["items"])
        item = self.state["items"][item_id]
        if item["kind"] == "date" and "interval_distance" in change:
            return
        if "interval_distance" in change and not item["interval_distance"]:
            self.is_strict = False
        if models.limit_error(item) and not change.keys() & LIMITS:
            return
        self.state["items"][item_id], _ = models.update_item(item, change)
        if "add_task" in change:
            self.wanted[item_id] = change["add_task"]
        self.sync()

    @precondition(lambda self: self.state["items"])
    @rule(data=st.data())
    def off_and_on(self, data) -> None:
        """2 quick changes of a job, each with its own pass."""
        item_id = self._draw(data, self.state["items"])
        key = data.draw(st.sampled_from(["enabled", "add_task"]))
        for value in (False, True):
            self.state["items"][item_id][key] = value
            if key == "add_task":
                self.wanted[item_id] = value
            self.sync()

    @precondition(lambda self: self.state["items"])
    @rule(data=st.data())
    def an_item_has_no_limit(self, data) -> None:
        """An import can bring such a job. Its task goes off until it has a limit."""
        item = self.state["items"][self._draw(data, self.state["items"])]
        if item["kind"] == "date":
            return
        item["interval_distance"] = item["interval_months"] = None
        self.is_strict = False
        self.sync()
        assert self.is_half_done or not any(
            task.get("enabled", True)
            for task in self.hk.listing()
            if task["id"] == item["hk_task_id"]
        )

    @precondition(lambda self: self.state["items"])
    @rule(data=st.data())
    def delete_item(self, data) -> None:
        item_id = self._draw(data, self.state["items"])
        document.delete_item(self.state, item_id, origin=None)
        self.sync()

    @precondition(lambda self: self.state["items"])
    @rule(
        data=st.data(),
        drive=st.integers(0, 3000),
        back=st.sampled_from([0, 0, 1, 40, 400]),
        has_reading=st.booleans(),
        cost=st.sampled_from([None, 10.0, 25.5]),
        notes=NOTES,
    )
    def log_service(self, data, drive, back, has_reading, cost, notes) -> None:
        item = self.state["items"][self._draw(data, self.state["items"])]
        car_id = item["car_id"]
        items = self._draw_items(data, car_id)
        self.drive(car_id, drive)
        now = self.odometer(car_id)
        reading = now if not back else max(0, now - 50 * back)
        self._log(
            car_id,
            {
                "items": items,
                "reading": reading if has_reading else None,
                "cost": cost,
                "notes": notes,
                "shop": "Ann's garage",
                "date": (self.now.date() - dt.timedelta(days=back)).isoformat(),
            },
        )
        self.sync()

    @precondition(lambda self: self.state["services"])
    @rule(data=st.data())
    def log_the_same_job_again(self, data) -> None:
        """A second service of 1 job on the same day, logged at the same time."""
        first = self.state["services"][self._draw(data, self.state["services"])]
        service = self._log(
            first["car_id"], {"items": first["items"][:1], "date": first["date"]}
        )
        service["logged"] = first["logged"]
        self.sync()

    @precondition(lambda self: self.state["services"])
    @rule(
        data=st.data(),
        change=st.sampled_from(
            [
                {"cost": 99.0},
                {"cost": None},
                {"notes": "Corrected"},
                {"notes": ""},
                {"reading": 9000.0},
                {"reading": None},
                {"date": "2026-01-02"},
                {"date": "2025-06-15", "cost": 12.0},
            ]
        ),
    )
    def edit_service(self, data, change) -> None:
        self._change_service(self._draw(data, self.state["services"]), change)
        self.sync()

    @precondition(lambda self: self.state["services"])
    @rule(data=st.data())
    def edit_the_jobs_of_a_service(self, data) -> None:
        service_id = self._draw(data, self.state["services"])
        car_id = self.state["services"][service_id]["car_id"]
        if any(i["car_id"] == car_id for i in self.state["items"].values()):
            self._change_service(service_id, {"items": self._draw_items(data, car_id)})
        self.sync()

    @precondition(lambda self: self.state["services"])
    @rule(data=st.data())
    def delete_service(self, data) -> None:
        document.delete_service(self.state, self._draw(data, self.state["services"]))
        self.sync()

    @precondition(lambda self: self.state["items"])
    @rule(data=st.data(), is_synced=st.booleans())
    def undo_a_tap_on_done(self, data, is_synced) -> None:
        """The undo can come before the first sync of the new service."""
        item = self.state["items"][self._draw(data, self.state["items"])]
        service = self._log(item["car_id"], {"items": [item["id"]]})
        if is_synced:
            self.sync()
            task = self._task_of(item["id"])
            if task and task["completions"]:
                # The history gives the date now, also when it goes again.
                self.chosen.pop(task["id"], None)
        document.delete_service(self.state, service["id"])
        self.sync()

    @precondition(lambda self: self.state["services"])
    @rule(data=st.data(), is_fast=st.booleans())
    def log_a_deleted_service_again(self, data, is_fast) -> None:
        """Home Keeper did not take the undo when the new service comes."""
        old = self.state["services"][self._draw(data, self.state["services"])]
        document.delete_service(self.state, old["id"])
        if not is_fast:
            self.refuse = {UNDO}
            self.stop_after = True
            self.sync()
        service = self._log(old["car_id"], {"items": old["items"], "date": old["date"]})
        service["logged"] = old["logged"]
        self.refuse = {UNDO}
        self.stop_after = False
        self.sync()

    @precondition(lambda self: self._completions())
    @rule(data=st.data(), is_old=st.booleans())
    def lose_a_completion_write(self, data, is_old) -> None:
        """The store write after ``complete_task`` failed.

        Version 0.1.0b2 (*is_old*) wrote nothing before the call.
        """
        task_id, ts = data.draw(st.sampled_from(self._completions()))
        service, item_id = tp.holder(self.state, task_id, ts)
        local = tp.completed_at(service, TZ)
        late = dt.datetime.fromisoformat(ts) - dt.datetime.fromisoformat(local)
        if not self._entry(task_id, ts):
            # A move waits for the next pass.
            return
        if not dt.timedelta(0) <= late <= tp.LOST_WINDOW:
            # A Home Keeper user moved it. No pass writes such a completion.
            return
        if not is_old:
            service["hk_completions"][item_id]["open"] = True
        elif tp.is_start(self.state["items"][item_id], ts, TZ):
            # Nothing says if it is the start of the job or the service.
            return
        else:
            del service["hk_completions"][item_id]
            # The first pass after the update works. With no mark and no pass, a delete
            # of the service leaves its completion.
            self.refuse = set()
        self.sync()

    @rule(data=st.data(), unit=st.sampled_from(["km", "mi"]))
    def change_the_unit(self, data, unit) -> None:
        self._set_unit(self._draw(data, self.state["cars"]), unit)

    def _set_unit(self, car_id: str, unit: str) -> None:
        car = self.state["cars"][car_id]
        if unit != car["unit"]:
            document.change_unit(self.state, copy.deepcopy(car), unit)
            self.sync()

    @rule(data=st.data(), name=st.sampled_from(["Red car", "Old car"]))
    def rename_a_car(self, data, name) -> None:
        self.state["cars"][self._draw(data, self.state["cars"])]["name"] = name
        self.sync()

    @precondition(lambda self: len(self.state["cars"]) > 1)
    @rule(data=st.data())
    def delete_a_car(self, data) -> None:
        document.delete_car(
            self.state, self._draw(data, self.state["cars"]), origin=None
        )
        self.sync()

    @rule(days=st.sampled_from([1, 20, 200, 400]), drive=st.integers(0, 9000))
    def time_passes(self, days, drive) -> None:
        self.now += dt.timedelta(days=days, hours=1)
        for car_id in self.state["cars"]:
            self.drive(car_id, drive)
        self.sync()

    # ── Home Keeper side ─────────────────────────────────────────────────────

    @precondition(lambda self: self.hk.tasks)
    @rule(data=st.data())
    def user_deletes_a_task(self, data) -> None:
        task_id = self._draw(data, self.hk.tasks)
        item_id = sync_invariants.item_of(self.hk.tasks[task_id])
        item = self.state["items"].get(item_id)
        # The task of a job that is off, or with no next date, is not needed.
        if item and item["hk_task_id"] == task_id and self._want(item) is not None:
            self.wanted[item_id] = False
        self._delete_task(task_id)
        self.sync()
        if item and self.is_half_done and item_id in self.state["items"]:
            # The pass did not see it. By the next pass, the job can need no task.
            self.unsure.add(item_id)

    def _delete_task(self, task_id: str) -> None:
        for entry in self.hk.tasks[task_id]["completions"]:
            self.gone += sum(d["quantity"] for d in entry.get("stock_drawn", []))
        self.hk.delete_task(task_id, force=True)
        self.is_strict = False

    # The events, as ``hk_sync`` follows them.

    def _heard(self, event: str, data: dict) -> None:
        if event == "task_completed":
            found = self.completions.completed(self.state, data, TZ)
            work = found and (self._follow, found, data)
        elif event == "task_uncompleted":
            undone = self.completions.uncompleted(data)
            work = undone and (self._undo, *undone)
        elif event == "task_completion_updated":
            is_own = self.completions.is_own(data, data["ts"])
            work = None if is_own else (self._edited, data)
        else:
            return
        if work:
            assert not self.is_in_pass, f"the sync follows its own {event}"
            self.todo.append(work)

    def _turn(self) -> None:
        """The event loop runs the work of the events. An undo waits 1 turn."""
        todo, self.todo = self.todo, []
        for do, *args in sorted(todo, key=lambda work: work[0] == self._undo):
            do(*args)

    def _follow(self, found: tuple[str, str, str], data: dict) -> None:
        kind, item_id, service_id = found
        if kind == "log":
            new_id = f"s{next(self.ids)}"

            def log(service_id: str) -> list | None:
                return document.log_completion(
                    self.state,
                    item_id,
                    data,
                    tz=TZ,
                    service_id=service_id,
                    today=self.today,
                    now=self.now.isoformat(),
                )

            assert log(new_id)
            assert log("twice") is None and "twice" not in self.state["services"]
            self.shops[new_id] = ""
        elif kind == "start":
            item = self.state["items"][item_id]
            start = tp.changed_start(self.state, item, data, TZ)
            document.change_start(self.state, item_id, start)
            self.seeds[data["task_id"]] = data["completed_at"]
        else:
            document.change_completion(
                self.state, service_id, item_id, data, tz=TZ, today=self.today
            )

    def _edited(self, data: dict) -> None:
        task_id, ts = data["task_id"], data["ts"]
        item_id = sync_steps.item_id_of(data)
        found = self.completions.held(self.state, item_id, task_id, ts, TZ)
        entry = self._entry(task_id, ts)
        if found and entry:
            self._follow(found, {**entry, "task_id": task_id, "completed_at": ts})

    def _undo(self, item_id: str, task_id: str, ts: str) -> None:
        if not self.completions.is_undone(task_id, ts):
            return
        found = self.completions.held(self.state, item_id, task_id, ts, TZ)
        if found is None:
            return
        if found[0] == "start":
            start = tp.undone_start(self.state["items"][item_id])
            document.change_start(self.state, item_id, start)
            return
        waiting = len(self.state["sync"]["undo"])
        document.remove_completion(self.state, task_id, ts, today=self.today)
        assert len(self.state["sync"]["undo"]) == waiting

    def _entry(self, task_id: str, ts: str) -> dict | None:
        rows = (self.hk.tasks.get(task_id) or {"completions": []})["completions"]
        return next((c for c in rows if c["ts"] == ts), None)

    @precondition(lambda self: self.hk.tasks)
    @rule(data=st.data(), back=st.sampled_from([0, 0, 30, 300]))
    def user_completes_a_task(self, data, back) -> None:
        task_id = self._draw(data, self.hk.tasks)
        if sync_invariants.item_of(self.hk.tasks[task_id]) not in self.state["items"]:
            return
        self.now += dt.timedelta(minutes=7)
        when = self.now - dt.timedelta(days=back)
        before = set(self.state["services"])
        self.hk.complete_task(task_id, when, note="From Home Keeper")
        self._turn()
        assert len(set(self.state["services"]) - before) == 1
        self.sync()

    @precondition(lambda self: self._completions())
    @rule(
        data=st.data(),
        changes=st.lists(
            st.tuples(
                st.sampled_from([None, -300, -2, 0, 3]),
                st.sampled_from([None, "", "Moved"]),
                st.sampled_from([None, 77.0]),
            ),
            min_size=1,
            max_size=3,
        ),
    )
    def user_changes_completions(self, data, changes) -> None:
        """Some undos (no days), moves and edits, all in 1 turn of the event loop."""
        before = set(self.state["services"])
        for days, note, cost in changes:
            there = [c for c in self._completions() if self._entry(*c)]
            if not there:
                break
            task_id, ts = data.draw(st.sampled_from(there))
            if days is None:
                self.hk.delete_completion(task_id, ts)
                continue
            if days:
                new = dt.datetime.fromisoformat(ts) + dt.timedelta(
                    days=days, seconds=13
                )
                if self._entry(task_id, new.isoformat()):
                    continue
                self.hk.move_completion(task_id, ts, new)
                ts = new.isoformat()
            if note is not None and not days:
                self.hk.update_completion(task_id, ts, note=note, cost=cost)
        self._turn()
        assert set(self.state["services"]) <= before
        self.sync()

    @precondition(lambda self: self._start_entries())
    @rule(data=st.data(), days=st.sampled_from([None, -300, -2, 3]))
    def user_changes_the_start(self, data, days) -> None:
        """A user deletes or moves the completion for the start of a job."""
        item_id, ts = data.draw(st.sampled_from(self._start_entries()))
        item = self.state["items"][item_id]
        before = copy.deepcopy(self.state["services"])
        start = dict(item["start"])
        if days is None:
            self.hk.delete_completion(item["hk_task_id"], ts)
        else:
            new = dt.datetime.fromisoformat(ts) + dt.timedelta(days=days, seconds=13)
            if self._entry(item["hk_task_id"], new.isoformat()):
                return
            self.hk.move_completion(item["hk_task_id"], ts, new)
            start["date"] = tp.local_date(new.isoformat(), TZ)
        self._turn()
        item = self.state["items"][item_id]
        assert self.state["services"] == before
        assert item["start"]["date"] == start["date"]
        self.sync()
        if days is None and item_id in self.state["items"] and not self.is_half_done:
            assert item["hk_task_id"] not in self.hk.tasks or not self._entry(
                item["hk_task_id"], ts
            )

    @rule(data=st.data(), is_new=st.booleans())
    def user_writes_in_the_start(self, data, is_new) -> None:
        """A user writes in the completion for a start, and then the unit changes."""
        if is_new or not self._start_entries():
            self.refuse = set()
            car_id = self._draw(data, self.state["cars"])
            self._new_job_with_a_part(car_id, last_date="2025-11-20", last_reading=9000)
        item_id, ts = data.draw(st.sampled_from(self._start_entries()))
        task_id = self.state["items"][item_id]["hk_task_id"]
        have = {k: v for k, v in self._entry(task_id, ts).items() if k == "reading"}
        self.written[task_id] = {
            "note": "Own work",
            "cost": 12.0,
            "who": "person.ann",
            "photo": "/api/image/1",
        }
        self.hk.update_completion(task_id, ts, **have, **self.written[task_id])
        self._turn()
        self.sync()
        car = self.state["cars"][self.state["items"][item_id]["car_id"]]
        self._set_unit(car["id"], "mi" if car["unit"] == "km" else "km")

    @rule(data=st.data(), change=st.sampled_from([{"notes": "New"}, {"cost": 8.0}]))
    def user_gives_the_second_job_a_cost(self, data, change) -> None:
        """The cost of a service is on its first job. The other one has its own."""
        rows = [
            (service_id, done)
            for service_id, service in sorted(self.state["services"].items())
            # 2 equal costs look like 1 cost that moved.
            if service["cost"] not in (None, 55.0)
            for item_id in [i for i in service["items"] if self._task_of(i)][1:]
            if (done := service["hk_completions"].get(item_id))
            and self._entry(done["task_id"], done["ts"])
        ]
        if not rows or self.is_half_done:
            return
        service_id, done = data.draw(st.sampled_from(rows))
        task_id, ts = done["task_id"], done["ts"]
        fields = {
            k: v
            for k, v in self._entry(task_id, ts).items()
            if k in ("note", "reading")
        }
        self.hk.update_completion(task_id, ts, **fields, cost=55.0)
        self._turn()
        self.sync()
        self._change_service(service_id, change)
        self.sync()
        if not self.is_half_done:
            assert self._entry(task_id, ts)["cost"] == 55.0

    def _task_of(self, item_id: str) -> dict | None:
        return self.hk.tasks.get(str(self.state["items"][item_id]["hk_task_id"]))

    @precondition(lambda self: not self.is_half_done)
    @rule(data=st.data())
    def user_makes_a_task_due_today(self, data) -> None:
        """A time job that nobody did, with no history in Home Keeper."""
        rows = [
            item
            for _, item in sorted(self.state["items"].items())
            if item.get("hk_due") and self._task_of(item["id"])
        ]
        if not rows:
            return
        self.now += dt.timedelta(minutes=3)
        self._choose_today(data.draw(st.sampled_from(rows)))
        self.sync()

    def _choose_today(self, item: dict) -> str:
        task = self._task_of(item["id"])
        self.hk.set_due_today(task["id"])
        self.chosen[task["id"]] = (task["next_due"], dict(item["hk_due"]))
        return task["next_due"]

    @rule(data=st.data())
    def a_job_gets_only_a_time_and_is_due_today(self, data) -> None:
        self.refuse = set()
        item = self._new_job_with_a_part(self._draw(data, self.state["cars"]))
        item_id = item["id"]

        def change(**data) -> dict:
            self.state["items"][item_id], _ = models.update_item(
                self.state["items"][item_id], data
            )
            self.sync()
            return self.state["items"][item_id]

        item = change(interval_distance=None, interval_months=6)
        task = self._task_of(item_id)
        assert not task["completions"]
        assert task["next_due"][:10] == self._evaluate(item)["date_limit"]
        self.now += dt.timedelta(minutes=3)
        chosen = self._choose_today(item)
        self.sync()
        change(name="Renamed")
        assert self._task_of(item_id)["next_due"] == chosen
        # With 3 months, the job is due after 100 days. Then the old date comes back.
        for months, days in ((9, 0), (6, 100), (3, 0), (6, 0)):
            item = change(interval_months=months)
            limit = self._evaluate(item)["date_limit"]
            due = self._task_of(item_id)["next_due"][:10]
            assert due == max(limit, self.today)
            self.now += dt.timedelta(days=days)

    def _start_entries(self) -> list[tuple[str, str]]:
        """The completions for a start, as ``(item_id, ts)``."""
        return [
            (item_id, ts)
            for item_id, item in sorted(self.state["items"].items())
            if (ts := self.seeds.get(str(item["hk_task_id"])))
            and item["hk_task_id"] in self.hk.tasks
            and self._entry(item["hk_task_id"], ts)
            and tp.holder(self.state, item["hk_task_id"], ts) is None
            and tp.is_start(item, ts, TZ)
        ]

    @rule(data=st.data())
    def user_skips_a_task_that_is_due(self, data) -> None:
        due = sorted(t for t, task in self.hk.tasks.items() if task["next_due"])
        if due:
            self.now += dt.timedelta(minutes=1)
            self.hk.skip_task(data.draw(st.sampled_from(due)))
            self.sync()

    @rule(data=st.data(), part=st.sampled_from(PARTS))
    def a_part_goes_or_comes_back(self, data, part) -> None:
        self.had_all_parts = False
        asset = self.hk.assets[self._draw(data, self.hk.assets)]
        key = (asset["id"], part)
        found = self.hk.part(*key)
        if found is None:
            asset["parts"].append(self.away.pop(key))
        else:
            asset["parts"].remove(found)
            self.away[key] = found
        self.sync()

    # ── The sync ─────────────────────────────────────────────────────────────

    @rule(
        places=st.sets(st.sampled_from(PLACES), min_size=1, max_size=4),
        is_late=st.booleans(),
        stop_after=st.booleans(),
    )
    def refuse_some_actions(self, places, is_late, stop_after) -> None:
        """The next pass runs, but these actions of its steps fail."""
        self.refuse = places
        self.is_late = is_late
        self.stop_after = stop_after

    def _new_job_with_a_part(self, car_id: str, **data) -> dict:
        """A usage job that has its task, its parts and its links."""
        car = self.state["cars"][car_id]
        part = {"asset_id": car["hk_asset_id"], "part_id": "filter", "quantity": 2}
        item = models.build_item(
            {
                "name": f"Job {len(self.state['items'])}",
                "interval_distance": 5000,
                "parts": [part],
                **data,
            },
            item_id=f"i{next(self.ids)}",
            car=car,
            today=self.today,
        )
        self.state["items"][item["id"]] = item
        self.wanted[item["id"]] = True
        self.sync()
        return item

    @rule(
        data=st.data(),
        is_old=st.booleans(),
        is_late=st.booleans(),
        stop_after=st.booleans(),
    )
    def the_part_links_fail(self, data, is_old, is_late, stop_after) -> None:
        """An old service gets a job with parts, or a job gets a part and a service.

        The old one must take nothing from the stock, and the new one must take its
        parts, also when Home Keeper refuses the links of the task.
        """
        car_id = self._draw(data, self.state["cars"])
        other = self._new_job_with_a_part(car_id)
        old = self._log(car_id, {"items": [other["id"]], "date": self.today})
        self.now += dt.timedelta(minutes=5)
        job = self._new_job_with_a_part(car_id)
        self.refuse = {"set_task_consumable"}
        self.is_late, self.stop_after = is_late, stop_after
        if is_old:
            self._change_service(old["id"], {"items": [other["id"], job["id"]]})
        else:
            self.now += dt.timedelta(minutes=5)
            job["parts"] = [{**job["parts"][0], "quantity": 3}]
            self._log(car_id, {"items": [job["id"]], "date": self.today})
        self.sync()

    @rule(data=st.data())
    def the_part_links_fail_for_an_hour(self, data) -> None:
        """Home Keeper refuses the links of a job in each pass. Its service comes."""
        car_id = self._draw(data, self.state["cars"])
        if self.hk.part(self.state["cars"][car_id]["hk_asset_id"], "filter") is None:
            return
        self.refuse = set()
        job = self._new_job_with_a_part(car_id)
        self.now += dt.timedelta(minutes=5)
        job["parts"] = [{**job["parts"][0], "quantity": 3}]
        service = self._log(car_id, {"items": [job["id"]], "date": self.today})
        self.is_late, self.stop_after = False, True
        for minutes in (0, 20, 39, 1):
            assert not service["hk_completions"]
            self.now += dt.timedelta(minutes=minutes)
            self.refuse = {"set_task_consumable"}
            self.sync()
        done = service["hk_completions"][job["id"]]
        assert self._entry(done["task_id"], done["ts"])
        self.sync()

    @precondition(lambda self: self._completions())
    @rule(
        data=st.data(),
        place=st.sampled_from(["move_completion", "update_completion"]),
        is_late=st.booleans(),
        is_deleted=st.booleans(),
    )
    def a_correction_fails(self, data, place, is_late, is_deleted) -> None:
        """A move or an edit fails, and maybe the user then deletes the service."""
        service_id = self._draw(data, self.state["services"])
        day = self.now.date() - dt.timedelta(days=data.draw(st.integers(1, 9)))
        self._change_service(service_id, {"date": day.isoformat(), "cost": 42.0})
        self.refuse = {place}
        self.is_late, self.stop_after = is_late, True
        self.sync()
        if is_deleted:
            document.delete_service(self.state, service_id)
        self.sync()

    def _want(self, item: dict) -> dict | None:
        return tp.desired_task(
            item,
            self.state["cars"][item["car_id"]],
            entity_id=ENTITIES[item["car_id"]],
            device_id=DEVICES[item["car_id"]],
            date_limit=self._evaluate(item)["date_limit"],
        )

    def _evaluate(self, item: dict) -> dict:
        return projections.evaluate_item(self.state, item, self.today, None)

    def plan_assets(self) -> dict:
        return tp.plan_assets(
            self.state["cars"],
            self.hk.asset_listing(),
            device_ids=DEVICES,
            entry_id=ENTRY,
        )

    def plan(self) -> dict:
        items = self.state["items"]
        rows = {i: self._evaluate(item) for i, item in items.items()}
        return tp.plan_tasks(
            self.state,
            self.hk.listing(),
            entity_ids=ENTITIES,
            device_ids=DEVICES,
            date_limits={i: row["date_limit"] for i, row in rows.items()},
            shown={c: self.odometer(c) for c in self.state["cars"]},
            overdue={i for i, r in rows.items() if r["status"] == schedule.OVERDUE},
            entry_id=ENTRY,
            tz=TZ,
            parts=tp.part_keys(self.hk.asset_listing()),
            stuck=self.steps.stuck,
        )

    def sync(self) -> None:
        refused, self.refuse = self.refuse, set()
        if refused:
            # A pass that fails in part, and maybe stops after its first rounds.
            self._pass(refused)
            self.is_half_done = self.stop_after
            if self.is_half_done:
                return
        self.is_half_done = False
        self._pass(set())
        assert not self.steps.failed and not self.state["sync"]["undo"]
        self.hk.tick()
        # The watcher can open a task. That needs no step.
        plan = self.plan()
        assert not any(plan.values()), plan

    def _pass(self, refused: set[str]) -> None:
        self.steps = sync_steps.StepLog(sync_steps.free(self.unlinked, self.now))
        self.is_in_pass = True
        queue = self.state["sync"]["undo"]
        for entry in list(queue):
            if UNDO in refused:
                # Home Keeper is not there. The undo waits for the next pass.
                continue
            if entry["task_id"] in self.hk.tasks:
                self.hk.delete_completion(**entry, origin="car_keeper")
            queue.remove(entry)
        for self.rounds in range(1, MAX_ROUNDS + 1):
            assets, tasks = self.plan_assets(), self.plan()
            assert tuple(tasks) == tp.TASK_STEPS
            groups = (
                (assets, sync_steps.asset_actions),
                (tasks, sync_steps.task_actions),
            )
            if all(self.steps.is_done(plan, self._text) for plan, _ in groups):
                self.unlinked = sync_steps.since(self.unlinked, self.steps, self.now)
                self.steps.stuck.clear()
                self.is_in_pass = False
                return
            for plan, actions in groups:
                self._apply(plan, actions, refused)
        raise AssertionError(f"the sync did not settle: {self.plan()}")

    @staticmethod
    def _text(kind: str, step: dict) -> str:
        """As ``HomeKeeperSync``: the kind and the ids."""
        return repr((kind, {k: v for k, v in step.items() if k.endswith("_id")}))

    def _apply(self, plan: dict, actions_of, refused: set[str]) -> None:
        """``HomeKeeperSync._apply`` and ``_act``."""
        for kind, step, text in self.steps.run(plan, self._text):
            self._check_step(kind, step)
            try:
                with self.completions.own(kind, step):
                    actions = actions_of(kind, copy.deepcopy(step))
                    reply = None
                    while True:
                        try:
                            action = actions.send(reply)
                        except StopIteration:
                            break
                        reply = self._act(action, refused)
            except Refused:
                if not refused:
                    raise
                self.steps.broke(kind, step, text, kind)

    def _act(self, action, refused: set[str]) -> dict | None:
        is_call = isinstance(action, sync_steps.Call)
        name = action.service if is_call else action.method
        if name in refused and not self.is_late:
            raise Refused(name)
        if not is_call:
            getattr(self, f"_write_{name}")(*action.args, **action.kwargs)
            reply = None
        elif name == "add_task":
            task = self.hk.add_task(action.data)
            for entry in task["completions"]:
                self.seeds[task["id"]] = entry["ts"]
            reply = {"task_id": task["id"]}
        elif name == "complete_task":
            reply = self.hk.complete_task(**action.data)
            self._tell_start(action.data)
        elif name == "delete_task":
            self._delete_task(action.data["task_id"])
            reply = None
        elif name == "add_asset":
            reply = self.hk.add_asset(action.data)
        elif name == "update_asset":
            data = dict(action.data)
            reply = self.hk.update_asset(data.pop("asset_id"), data)
        elif name == "update_task":
            data = dict(action.data)
            if {"interval", "recurrence_type"} & {*data}:
                self.chosen.pop(data["task_id"], None)
            reply = self.hk.update_task(data.pop("task_id"), data)
        else:
            reply = getattr(self.hk, name)(**action.data)
        if name in refused:
            raise Refused(f"no reply to {name}")
        return reply

    def _tell_start(self, data: dict) -> None:
        """A completion for a start is only for a real last service."""
        task_id, ts = data["task_id"], data["completed_at"]
        held = [
            (done["task_id"], done["ts"])
            for service in self.state["services"].values()
            for done in service["hk_completions"].values()
        ]
        if (task_id, ts) not in held:
            item = self.state["items"][sync_invariants.item_of(self.hk.tasks[task_id])]
            assert item["start"]["done"], "nobody did this job"
            self.seeds[task_id] = ts

    def _check_step(self, kind: str, step: dict) -> None:
        if kind == "completes" and step["task_id"] not in self.steps.free:
            # The completion takes the parts of the job from the stock.
            parts = tp.task_parts(
                self.state["items"][step["item_id"]],
                tp.part_keys(self.hk.asset_listing()),
            )
            have = self.hk.tasks[step["task_id"]]["source"].get("parts") or []
            assert tp._key(have) == tp._key(parts), "a service takes no parts"

    # The store.

    def _write_set_bookkeeping(self, section: str, key: str, **values: str) -> None:
        self.state[section][key].update(values)

    def _write_unlink_task(self, item_id: str) -> None:
        self.state["items"][item_id]["hk_task_id"] = None

    def _write_forget_task(self, item_id: str, origin: str) -> None:
        document.forget_task(self.state, item_id, origin=origin)

    def _write_set_completion(
        self, service_id: str, item_id: str, completion: dict, seen: dict
    ) -> None:
        assert seen == history.completion_view(self.state["services"][service_id])
        document.set_completion(self.state, service_id, item_id, completion, seen=seen)

    # ── Invariants ───────────────────────────────────────────────────────────

    @invariant()
    def home_keeper_is_the_same(self) -> None:
        if self.is_half_done:
            return
        wants = {i: self._want(item) for i, item in self.state["items"].items()}
        sync_invariants.check(
            tp, self.state, self.hk, wants, TZ, is_strict=self.is_strict
        )

    @invariant()
    def home_keeper_says_only_what_somebody_did(self) -> None:
        """A completion with no service is a start, and no step sent it as done."""
        if self.is_half_done:
            return
        for item_id, item in self.state["items"].items():
            task = self.hk.tasks.get(str(item["hk_task_id"]))
            for entry in task["completions"] if task else []:
                if tp.holder(self.state, task["id"], entry["ts"]) is None:
                    assert entry["ts"] == self.seeds[task["id"]], item_id
                    assert tp.is_start(item, entry["ts"], TZ)

    @invariant()
    def a_reading_in_home_keeper_is_no_guess(self) -> None:
        """A service with no known reading has none in Home Keeper."""
        if self.is_half_done:
            return
        for service in self.state["services"].values():
            for item_id, done in service["hk_completions"].items():
                item = self.state["items"][item_id]
                if service["reading"] is not None or not item["interval_distance"]:
                    continue
                entry = self._entry(done["task_id"], done["ts"])
                # A deleted task of a job that is off has no entry.
                assert entry is None or entry.get("reading") == done.get("guess")

    @invariant()
    def a_task_with_no_history_is_due_when_its_job_is(self) -> None:
        for task_id in list(self.chosen):
            task = self.hk.tasks.get(task_id)
            if task is None or task["completions"] or task["skips"]:
                # The history gives the date now, also when it goes again.
                del self.chosen[task_id]
        if self.is_half_done:
            return
        for item in self.state["items"].values():
            task = self.hk.tasks.get(str(item["hk_task_id"]))
            want = self._want(item)
            if (
                task is None
                or want is None
                or want["recurrence_type"] != tp.FLOATING
                or task["completions"]
                or task["skips"]
            ):
                continue
            chosen, mark = self.chosen.get(task["id"], (None, None))
            if chosen and item["hk_due"] == mark:
                assert task["next_due"] == chosen
                continue
            limit = self._evaluate(item)["date_limit"]
            due = task["next_due"][:10]
            assert due == limit or (due <= self.today and limit <= self.today)

    @invariant()
    def each_car_has_1_appliance(self) -> None:
        if self.is_half_done:
            return
        owned = {
            a["managed_by"]["car_id"]: a
            for a in self.hk.assets.values()
            if a["managed_by"]
        }
        assert set(owned) == set(self.state["cars"])
        for car_id, car in self.state["cars"].items():
            assert owned[car_id]["id"] == car["hk_asset_id"]
            assert owned[car_id]["name"] == car["name"]
        # The appliance of a deleted car stays, and its stock is the one of the user.
        assert len(self.hk.assets) == len(CARS)

    @invariant()
    def the_words_of_a_user_stay(self) -> None:
        for task_id, written in self.written.items():
            ts = self.seeds[task_id]
            if tp.holder(self.state, task_id, ts) is None:
                entry = self._entry(task_id, ts)
                assert entry is None or written.items() <= entry.items()

    @invariant()
    def settles_fast(self) -> None:
        assert self.rounds <= 6

    @invariant()
    def only_the_user_stops_a_task(self) -> None:
        if self.is_half_done:
            return
        for item_id, item in self.state["items"].items():
            if item_id in self.unsure:
                self.wanted[item_id] = item["add_task"]
            assert item["add_task"] is self.wanted[item_id]
        self.unsure.clear()

    @invariant()
    def the_shop_stays(self) -> None:
        for service_id, service in self.state["services"].items():
            assert service["shop"] == self.shops[service_id]

    @precondition(lambda self: self.had_all_parts)
    @invariant()
    def the_stock_adds_up(self) -> None:
        taken = self.gone + sum(
            d["quantity"]
            for task in self.hk.tasks.values()
            for c in task["completions"]
            for d in c.get("stock_drawn", [])
        )
        stock = sum(p["stock"] for a in self.hk.assets.values() for p in a["parts"])
        assert round(stock + taken, 3) == STOCK * len(PARTS) * len(CARS)


ReconcileMachine.TestCase.settings = STATEFUL
TestReconcile = ReconcileMachine.TestCase
