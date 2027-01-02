"""State machine test (d): the reconcile of Car Keeper with Home Keeper.

The model has 2 cars, their jobs and service records, and a Home Keeper
(``tests/fakes/home_keeper_model.py``), which refuses and counts as the real one does.
The rules change either side: an admin adds, edits, turns off and deletes jobs, and
renames, converts and deletes a car. A user logs, edits and deletes services. A Home
Keeper user completes, moves, edits, undoes and skips. A part goes, and time passes, up
to some years. Each change of the document is the one of the store (``document.py``).
After each rule, the sync runs ``plan_assets`` and ``plan_tasks`` and applies the steps,
with the real ``StepLog``, until a plan is empty. A rule can make some kinds of steps
fail for 1 pass. Then a good pass follows, or the next rule meets the half-done state.

The rules that must be true after a pass with no error are in
``tests/fakes/sync_invariants.py``. Here are the ones that need the past:

- The sync settles in a small number of rounds.
- A job loses ``add_task`` only when the user deleted its task in Home Keeper.
- A move or an edit in Home Keeper never changes the shop of a service.
- The parts of all completions and the stock add up to the first stock.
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
import ex.task_plan as tp
import sync_invariants
from home_keeper_model import HomeKeeperModel, Refused
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule
from stateful import STATEFUL

CARS = ("car", "van")
ENTITIES = {c: f"sensor.{c}_odometer" for c in CARS}
DEVICES = {c: f"device-{c}" for c in CARS}
#: A kind of ``refuse_some_steps`` that is no step of a plan.
UNDO = "undo"
ENTRY = "entry"
TZ = ZoneInfo("America/Los_Angeles")
STOCK = 1000
MAX_ROUNDS = 8
PARTS = ("filter", "oil")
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
NOTES = st.sampled_from(["", "Full service", "Old filter was dirty"])


class ReconcileMachine(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self.now = dt.datetime(2026, 1, 5, 9, tzinfo=TZ)
        self.hk = HomeKeeperModel(
            lambda: self.now, read=lambda entity, attribute: self._read(entity)
        )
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
        #: True after a pass with an error that no good pass followed.
        self.is_half_done = False
        self.stop_after = False
        #: ``is_strict`` of ``sync_invariants.check``.
        self.is_strict = True
        #: The parts that were away.
        self.away: dict[tuple[str, str], dict] = {}
        #: Home Keeper gives nothing back to a part that is away.
        self.had_all_parts = True
        self.steps = tp.StepLog()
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
        parts=st.lists(st.sampled_from(PARTS), unique=True),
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
                    {"asset_id": car["hk_asset_id"], "part_id": p, "quantity": 2}
                    for p in parts
                ],
                "last_date": start,
                **kind,
            },
            item_id=f"i{next(self.ids)}",
            car=car,
            today=self.today,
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
    @rule(data=st.data())
    def lose_a_completion_write(self, data) -> None:
        """The store write after ``complete_task`` failed: the service forgets it."""
        task_id, ts = data.draw(st.sampled_from(self._completions()))
        service, item_id = tp.holder(self.state, task_id, ts)
        local = tp.completed_at(service, TZ)
        late = dt.datetime.fromisoformat(ts) - dt.datetime.fromisoformat(local)
        if not dt.timedelta(0) <= late <= tp.LOST_WINDOW:
            # A Home Keeper user moved it. No pass writes such a completion.
            return
        del service["hk_completions"][item_id]
        self.sync()

    @rule(data=st.data(), unit=st.sampled_from(["km", "mi"]))
    def change_the_unit(self, data, unit) -> None:
        car = self.state["cars"][self._draw(data, self.state["cars"])]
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

    @precondition(lambda self: self.hk.tasks)
    @rule(data=st.data(), back=st.sampled_from([0, 0, 30, 300]))
    def user_completes_a_task(self, data, back) -> None:
        task_id = self._draw(data, self.hk.tasks)
        if sync_invariants.item_of(self.hk.tasks[task_id]) not in self.state["items"]:
            return
        self.now += dt.timedelta(minutes=7)
        when = self.now - dt.timedelta(days=back)
        self.hk.complete_task(task_id, when, note="From Home Keeper")
        entry = self.hk.tasks[task_id]["completions"][-1]
        item_id = sync_invariants.item_of(self.hk.tasks[task_id])
        event = {**entry, "task_id": task_id, "completed_at": entry["ts"]}
        service_id = f"s{next(self.ids)}"

        def log(new_id: str) -> list | None:
            return document.log_completion(
                self.state,
                item_id,
                event,
                tz=TZ,
                service_id=new_id,
                today=self.today,
                now=self.now.isoformat(),
            )

        assert log(service_id)
        assert self.state["services"][service_id]["origin"] == "home_keeper"
        assert log("twice") is None and "twice" not in self.state["services"]
        self.shops[service_id] = ""
        self.sync()

    @precondition(lambda self: self._completions())
    @rule(
        data=st.data(),
        days=st.sampled_from([-300, -2, 0, 3]),
        note=st.sampled_from([None, "", "Moved"]),
        cost=st.sampled_from([None, 77.0]),
    )
    def user_changes_a_completion(self, data, days, note, cost) -> None:
        """A move, an edit, or both, as ``hk_sync`` follows them."""
        task_id, ts = data.draw(st.sampled_from(self._completions()))
        service, item_id = tp.holder(self.state, task_id, ts)
        if days:
            new = dt.datetime.fromisoformat(ts) + dt.timedelta(days=days, seconds=13)
            if any(
                c["ts"] == new.isoformat()
                for c in self.hk.tasks[task_id]["completions"]
            ):
                return
            self.hk.move_completion(task_id, ts, new)
            ts = new.isoformat()
        if note is not None:
            self.hk.update_completion(task_id, ts, note=note, cost=cost)
        entry = next(c for c in self.hk.tasks[task_id]["completions"] if c["ts"] == ts)
        done = {**entry, "task_id": task_id, "completed_at": ts}
        document.change_completion(
            self.state, service["id"], item_id, done, tz=TZ, today=self.today
        )
        self.sync()

    @precondition(lambda self: self._completions())
    @rule(data=st.data())
    def user_undoes_a_completion(self, data) -> None:
        task_id, ts = data.draw(st.sampled_from(self._completions()))
        service, item_id = tp.holder(self.state, task_id, ts)
        others = [i for i in service["items"] if i != item_id]
        waiting = len(self.state["sync"]["undo"])
        self.hk.delete_completion(task_id, ts)
        document.remove_completion(self.state, task_id, ts, today=self.today)
        assert len(self.state["sync"]["undo"]) == waiting
        left = self.state["services"].get(service["id"])
        assert (left["items"] if left else []) == others
        self.sync()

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
        kinds=st.sets(st.sampled_from((UNDO, *tp.TASK_STEPS)), min_size=1, max_size=4),
        stop_after=st.booleans(),
    )
    def refuse_some_steps(self, kinds, stop_after) -> None:
        """The next pass runs, but these kinds of steps fail."""
        self.refuse = kinds
        self.stop_after = stop_after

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
        self.steps = tp.StepLog()
        queue = self.state["sync"]["undo"]
        for entry in list(queue):
            if UNDO in refused:
                # Home Keeper is not there. The undo waits for the next pass.
                continue
            if entry["task_id"] in self.hk.tasks:
                self.hk.delete_completion(**entry, origin="car_keeper")
            queue.remove(entry)
        for self.rounds in range(1, MAX_ROUNDS + 1):
            is_settled = not self._apply_assets()
            plan = self.plan()
            if is_settled and not any(
                repr((kind, step)) not in self.steps.failed
                for kind, steps in plan.items()
                for step in steps
            ):
                self.steps.stuck.clear()
                return
            self.apply(plan, refused)
        raise AssertionError(f"the sync did not settle: {self.plan()}")

    def _apply_assets(self) -> bool:
        plan = self.plan_assets()
        for kind, steps in plan.items():
            for step in steps:
                if kind == "adds":
                    self.hk.add_asset(step["fields"])
                elif kind == "binds":
                    self.state["cars"][step["car_id"]]["hk_asset_id"] = step["asset_id"]
                elif kind == "updates":
                    fields = dict(step["fields"])
                    if "name" in fields:
                        name = fields.pop("name")
                        self.hk.update_managed_asset(step["asset_id"], name)
                    self.hk.update_asset(step["asset_id"], fields)
                else:
                    assert kind == "releases"
                    self.hk.update_asset(step["asset_id"], {"managed_by": None})
        return any(plan.values())

    def apply(self, plan: dict, refused: set[str]) -> None:
        """``HomeKeeperSync._apply``: a step that fails does not stop the others."""
        assert tuple(plan) == tp.TASK_STEPS
        self.steps.start_plan()
        for kind, steps in plan.items():
            for step in steps:
                text = repr((kind, step))
                if self.steps.skips(kind, step, text):
                    continue
                try:
                    if kind in refused:
                        raise Refused(kind)
                    self._step(kind, copy.deepcopy(step))
                except Refused:
                    if not refused:
                        raise
                    self.steps.failed[text] = kind
                    self.steps.broke(kind, step)

    def _hold(self, step: dict, completion: dict) -> None:
        if step["service_id"] is not None:
            service = self.state["services"][step["service_id"]]
            assert step["seen"] == history.completion_view(service)
            guess = {} if step.get("guess") is None else {"guess": step["guess"]}
            document.set_completion(
                self.state,
                step["service_id"],
                step["item_id"],
                {**completion, **guess},
                seen=step["seen"],
            )

    def _step(self, kind: str, step: dict) -> None:
        hk, items = self.hk, self.state["items"]
        if kind == "deletes":
            self._delete_task(step["task_id"])
        elif kind == "unlinks":
            items[step["item_id"]]["hk_task_id"] = None
        elif kind == "forgets":
            document.forget_task(self.state, step["item_id"], origin="home_keeper")
        elif kind == "adds":
            items[step["item_id"]]["hk_task_id"] = hk.add_task(step["fields"])["id"]
        elif kind == "binds":
            items[step["item_id"]]["hk_task_id"] = step["task_id"]
        elif kind in ("updates", "arms"):
            hk.update_task(step["task_id"], step["fields"])
        elif kind == "records":
            self._hold(step, step["completion"])
        elif kind == "edits":
            ts = step["ts"]
            if step["move_to"]:
                hk.move_completion(step["task_id"], ts, step["move_to"])
                ts = step["move_to"]
            if step["fields"] is not None:
                hk.update_completion(step["task_id"], ts, **step["fields"])
            self._hold(step, {"task_id": step["task_id"], "ts": ts})
        elif kind == "unseeds":
            hk.delete_completion(**step)
        elif kind in ("clears", "consumables"):
            hk.set_task_consumable(**step)
        elif kind in ("replays", "completes"):
            fields = step["fields"]
            hk.complete_task(**fields, origin="car_keeper")
            self._hold(step, {"task_id": step["task_id"], "ts": fields["completed_at"]})
        else:
            assert kind == "meters"
            hk.set_task_meter(**step)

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
        assert stock + taken == STOCK * len(PARTS) * len(CARS)


ReconcileMachine.TestCase.settings = STATEFUL
TestReconcile = ReconcileMachine.TestCase
