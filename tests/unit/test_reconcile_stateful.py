"""State machine test (d): the reconcile of Car Keeper with Home Keeper.

The model has 1 car, its jobs, its service records and a Home Keeper
(``tests/fakes/home_keeper_model.py``), which refuses and counts as the real one does.
The rules change either side: an admin adds, edits, turns off and deletes jobs and
changes the unit, a user logs, edits and deletes services, a Home Keeper user completes,
moves, edits, undoes and skips, a part goes, and time passes, up to some years. After
each rule, the sync runs ``task_plan.plan_tasks`` and applies the steps until a plan is
empty. A rule can make some kinds of steps fail for 1 pass. Then a good pass follows, or
the next rule meets the half-done state.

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

import ex.history as history
import ex.models as models
import ex.projections as projections
import ex.readings as readings
import ex.schedule as schedule
import ex.task_plan as tp
import ex.units as units
import sync_invariants
from home_keeper_model import HomeKeeperModel, Refused
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule
from stateful import STATEFUL

CAR = "car"
ENTITY = "sensor.car_odometer"
DEVICE = "device-car"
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
            lambda: self.now, read=lambda entity, attribute: self.odometer
        )
        asset = self.hk.add_asset({"name": "Car"})
        self.asset = asset["id"]
        asset["parts"] = [{"id": p, "stock": STOCK} for p in PARTS]
        self.state = models.empty_state()
        self.state["cars"][CAR] = models.build_car(
            {"name": "Car", "odometer": 10000},
            car_id=CAR,
            today=self.today,
            default_unit="km",
        )
        self.state["readings"][CAR] = []
        self.drive(0)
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
        self.away: dict[str, dict] = {}
        #: Home Keeper gives nothing back to a part that is away.
        self.had_all_parts = True
        self.failed: list[str] = []
        self.stuck: set[str] = set()
        #: The parts that deleted tasks took.
        self.gone = 0.0

    # ── Help ─────────────────────────────────────────────────────────────────

    @property
    def car(self) -> dict:
        return self.state["cars"][CAR]

    @property
    def odometer(self) -> float:
        return self.car["odometer"]["value"]

    @property
    def today(self) -> str:
        return self.now.date().isoformat()

    def drive(self, distance: int) -> None:
        outcome = readings.typed(
            self.car["odometer"],
            self.car["odometer"]["value"] + distance,
            self.now.isoformat(),
        )
        self.car["odometer"] = outcome.odometer
        self.state["readings"][CAR] = readings.add(
            self.state["readings"][CAR], outcome.reading
        )

    def _refresh(self) -> None:
        self.state["items"].update(
            history.refresh(
                self.state["items"],
                self.state["services"],
                list(self.state["items"]),
                self.state["readings"],
            )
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

    def _log(self, data: dict, origin: str | None = None) -> dict:
        service = models.build_service(
            data,
            service_id=f"s{next(self.ids)}",
            car=self.car,
            items=self.state["items"],
            today=self.today,
            now=self.now.isoformat(),
            origin=origin,
        )
        self.state["services"][service["id"]] = service
        self.shops[service["id"]] = service["shop"]
        return service

    def _change_service(
        self, service_id: str, data: dict, hk_completions: dict | None = None
    ) -> None:
        """``CarStore.update_service``."""
        old = self.state["services"][service_id]
        new, changed = models.update_service(
            old, data, self.car, self.state["items"], self.today
        )
        new["hk_completions"] = {
            k: dict(v) for k, v in old["hk_completions"].items() if k in new["items"]
        }
        if history.completion_view(new) != history.completion_view(old):
            for done in new["hk_completions"].values():
                done["edit"] = True
        for item_id, done in (hk_completions or {}).items():
            is_open = old["hk_completions"][item_id].get("edit") or (
                "reading" in changed and "reading" not in data
            )
            edit = {"edit": True} if is_open else {}
            new["hk_completions"][item_id] = {**done, **edit}
        if hk_completions is None:
            self.state["sync"]["undo"] += [
                {"task_id": v["task_id"], "ts": v["ts"]}
                for k, v in old["hk_completions"].items()
                if k not in new["items"]
            ]
        self.state["services"][service_id] = new

    # ── Car Keeper side ──────────────────────────────────────────────────────

    @rule(
        kind=ITEM_KINDS,
        add_task=st.booleans(),
        parts=st.lists(st.sampled_from(PARTS), unique=True),
        start=st.sampled_from([None, "2025-11-20"]),
        known=st.booleans(),
    )
    def add_item(self, kind, add_task, parts, start, known) -> None:
        item = models.build_item(
            {
                "name": f"Job {len(self.state['items'])}",
                "add_task": add_task,
                "parts": [
                    {"asset_id": self.asset, "part_id": p, "quantity": 2} for p in parts
                ],
                "last_date": start,
                **kind,
            },
            item_id=f"i{next(self.ids)}",
            car=self.car,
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
        del self.state["items"][item_id]
        for service_id, service in list(self.state["services"].items()):
            if item_id in service["items"]:
                service["items"] = [i for i in service["items"] if i != item_id]
                service["hk_completions"].pop(item_id, None)
                if not service["items"]:
                    del self.state["services"][service_id]
        self._refresh()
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
        items = data.draw(
            st.lists(
                st.sampled_from(sorted(self.state["items"])), min_size=1, unique=True
            )
        )
        self.drive(drive)
        reading = self.odometer if not back else max(0, self.odometer - 50 * back)
        self._log(
            {
                "items": items,
                "reading": reading if has_reading else None,
                "cost": cost,
                "notes": notes,
                "shop": "Ann's garage",
                "date": (self.now.date() - dt.timedelta(days=back)).isoformat(),
            }
        )
        self._refresh()
        self.sync()

    @precondition(lambda self: self.state["services"])
    @rule(data=st.data())
    def log_the_same_job_again(self, data) -> None:
        """A second service of 1 job on the same day, logged at the same time."""
        first = self.state["services"][self._draw(data, self.state["services"])]
        service = self._log({"items": first["items"][:1], "date": first["date"]})
        service["logged"] = first["logged"]
        self._refresh()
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
        self._refresh()
        self.sync()

    @precondition(lambda self: self.state["services"])
    @rule(data=st.data())
    def edit_the_jobs_of_a_service(self, data) -> None:
        service_id = self._draw(data, self.state["services"])
        items = data.draw(
            st.lists(
                st.sampled_from(sorted(self.state["items"])), min_size=1, unique=True
            )
        )
        self._change_service(service_id, {"items": items})
        self._refresh()
        self.sync()

    @precondition(lambda self: self.state["services"])
    @rule(data=st.data())
    def delete_service(self, data) -> None:
        service = self.state["services"].pop(self._draw(data, self.state["services"]))
        self.state["sync"]["undo"] += [
            {"task_id": d["task_id"], "ts": d["ts"]}
            for d in service["hk_completions"].values()
        ]
        self._refresh()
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

    @rule(unit=st.sampled_from(["km", "mi"]))
    def change_the_unit(self, unit) -> None:
        """``CarStore._change_unit``."""
        old = self.car["unit"]
        if unit == old:
            return
        self.car["unit"] = unit
        self.car["odometer"] = readings.convert_odometer(
            self.car["odometer"], old, unit
        )
        self.state["readings"][CAR] = readings.convert_readings(
            self.state["readings"][CAR], old, unit
        )
        for item in self.state["items"].values():
            if item["interval_distance"]:
                item["interval_distance"] = units.round_interval(
                    units.convert(item["interval_distance"], old, unit)
                )
            if item["start"]["reading"] is not None:
                item["start"]["reading"] = units.round_reading(
                    units.convert(item["start"]["reading"], old, unit)
                )
        for service in self.state["services"].values():
            if service["reading"] is not None:
                service["reading"] = units.round_reading(
                    units.convert(service["reading"], old, unit)
                )
            for done in service["hk_completions"].values():
                done["edit"] = True
        self._refresh()
        self.sync()

    @rule(days=st.sampled_from([1, 20, 200, 400]), drive=st.integers(0, 9000))
    def time_passes(self, days, drive) -> None:
        self.now += dt.timedelta(days=days, hours=1)
        self.drive(drive)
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
        service = self._log(
            tp.service_from_completion(
                {**entry, "completed_at": entry["ts"]}, self.state["items"][item_id], TZ
            ),
            origin="home_keeper",
        )
        service["hk_completions"] = {item_id: {"task_id": task_id, "ts": entry["ts"]}}
        self._refresh()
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
        changes = tp.service_changes(self.state, service, item_id, done, TZ)
        item = self.state["items"][item_id]
        self._change_service(
            service["id"],
            changes,
            {item_id: tp.changed_completion(service, item, done)},
        )
        self._refresh()
        self.sync()

    @precondition(lambda self: self._completions())
    @rule(data=st.data())
    def user_undoes_a_completion(self, data) -> None:
        task_id, ts = data.draw(st.sampled_from(self._completions()))
        service, item_id = tp.holder(self.state, task_id, ts)
        self.hk.delete_completion(task_id, ts)
        items = [i for i in service["items"] if i != item_id]
        if items:
            self._change_service(service["id"], {"items": items}, {})
        else:
            del self.state["services"][service["id"]]
        self._refresh()
        self.sync()

    @rule(data=st.data())
    def user_skips_a_task_that_is_due(self, data) -> None:
        due = sorted(t for t, task in self.hk.tasks.items() if task["next_due"])
        if due:
            self.now += dt.timedelta(minutes=1)
            self.hk.skip_task(data.draw(st.sampled_from(due)))
            self.sync()

    @rule(part=st.sampled_from(PARTS))
    def a_part_goes_or_comes_back(self, part) -> None:
        self.had_all_parts = False
        asset = self.hk.assets[self.asset]
        found = self.hk.part(self.asset, part)
        if found is None:
            asset["parts"].append(self.away.pop(part))
        else:
            asset["parts"].remove(found)
            self.away[part] = found
        self.sync()

    # ── The sync ─────────────────────────────────────────────────────────────

    @rule(
        kinds=st.sets(st.sampled_from(tp.TASK_STEPS), min_size=1, max_size=4),
        stop_after=st.booleans(),
    )
    def refuse_some_steps(self, kinds, stop_after) -> None:
        """The next pass runs, but these kinds of steps fail."""
        self.refuse = kinds
        self.stop_after = stop_after

    def _want(self, item: dict) -> dict | None:
        return tp.desired_task(
            item,
            self.car,
            entity_id=ENTITY,
            device_id=DEVICE,
            date_limit=self._evaluate(item)["date_limit"],
        )

    def _evaluate(self, item: dict) -> dict:
        return projections.evaluate_item(self.state, item, self.today, None)

    def plan(self) -> dict:
        items = self.state["items"]
        rows = {i: self._evaluate(item) for i, item in items.items()}
        return tp.plan_tasks(
            self.state,
            self.hk.listing(),
            entity_ids={CAR: ENTITY},
            device_ids={CAR: DEVICE},
            date_limits={i: row["date_limit"] for i, row in rows.items()},
            shown={CAR: self.odometer},
            overdue={i for i, r in rows.items() if r["status"] == schedule.OVERDUE},
            entry_id=ENTRY,
            tz=TZ,
            parts=tp.part_keys(self.hk.asset_listing()),
            stuck=self.stuck,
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
        assert not self.failed
        self.hk.tick()
        # The watcher can open a task. That needs no step.
        plan = self.plan()
        assert not any(plan.values()), plan

    def _pass(self, refused: set[str]) -> None:
        self.failed = []
        self.stuck = set()
        for entry in self.state["sync"]["undo"]:
            if entry["task_id"] in self.hk.tasks:
                self.hk.delete_completion(**entry, origin="car_keeper")
        self.state["sync"]["undo"] = []
        for self.rounds in range(1, MAX_ROUNDS + 1):
            plan = self.plan()
            if not any(
                repr((kind, step)) not in self.failed
                for kind, steps in plan.items()
                for step in steps
            ):
                self.stuck = set()
                return
            self.apply(plan, refused)
        raise AssertionError(f"the sync did not settle: {self.plan()}")

    def apply(self, plan: dict, refused: set[str]) -> None:
        """``HomeKeeperSync._apply``: a step that fails does not stop the others."""
        assert tuple(plan) == tp.TASK_STEPS
        broken = set()
        for kind, steps in plan.items():
            for step in steps:
                key = repr((kind, step))
                task_id = step.get("task_id")
                try:
                    if (
                        kind in refused
                        or key in self.failed
                        or (tp.NEEDS.get(kind), task_id) in broken
                    ):
                        raise Refused(kind)
                    self._step(kind, copy.deepcopy(step))
                except Refused:
                    if not refused:
                        raise
                    broken.add((kind, task_id))
                    self.failed.append(key)
                    if kind in tp.REPLAY_STEPS:
                        self.stuck.add(task_id)

    def _hold(self, step: dict, completion: dict) -> None:
        if step["service_id"] is not None:
            service = self.state["services"][step["service_id"]]
            assert step["seen"] == history.completion_view(service)
            guess = {} if step.get("guess") is None else {"guess": step["guess"]}
            service["hk_completions"][step["item_id"]] = {**completion, **guess}

    def _step(self, kind: str, step: dict) -> None:
        hk, items = self.hk, self.state["items"]
        if kind == "deletes":
            self._delete_task(step["task_id"])
        elif kind == "unlinks":
            items[step["item_id"]]["hk_task_id"] = None
        elif kind == "forgets":
            items[step["item_id"]].update(hk_task_id=None, add_task=False)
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
        stock = sum(p["stock"] for p in self.hk.assets[self.asset]["parts"])
        assert stock + taken == STOCK * len(PARTS)


ReconcileMachine.TestCase.settings = STATEFUL
TestReconcile = ReconcileMachine.TestCase
