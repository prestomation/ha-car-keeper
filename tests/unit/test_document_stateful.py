"""A model test of the full document (``document.py``).

A Hypothesis state machine adds, edits and deletes cars, jobs and service records, types
and corrects readings, changes the unit, lets days pass and runs the due check. The
times have the local offset, and the clock starts near the end of summer time.

The model keeps what it needs in its own way: the distances in meters, the parts that
the services used, and the due points that fired. After each step:

- Each record has its car, and a service has no job that is gone.
- Each distance is the one that the user typed, in the unit of its car now.
- The readings are in time order, and the last one is the odometer.
- ``last_done`` follows from the history.
- The stock queue adds up to the parts of the services.
- Each Home Keeper completion is on its service, in the undo queue, or gone.
- A due point fires 1 event, also after a change of the unit.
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
import ex.units as units
import pytest
from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    initialize,
    invariant,
    precondition,
    rule,
)
from stateful import STATEFUL

TZ = ZoneInfo("America/Los_Angeles")
KINDS = st.sampled_from(
    [
        {"interval_distance": 5000},
        {"interval_distance": 10000, "interval_months": 12, "lead_distance": 1500},
        {"interval_months": 1},
        {"kind": "date", "due_date": "2026-12-15", "interval_months": 12},
    ]
)
PARTS = st.sampled_from([[], [("filter", 1)], [("oil", 2), ("filter", 1)]])


class DocumentMachine(RuleBasedStateMachine):
    @initialize()
    def start(self) -> None:
        self.at = dt.datetime(2026, 11, 1, 8, 30, tzinfo=dt.UTC)
        self.ids = itertools.count()
        self.state = models.empty_state()
        #: The typed distances in meters, by record, and the steps of their rounding.
        self.metres: dict[tuple[str, str], float] = {}
        self.slack: dict[str, float] = {}
        #: The parts of the services that are there, or were there with their car.
        self.used: dict[str, list[dict]] = {}
        #: The Home Keeper completions that Home Keeper has.
        self.there: set[str] = set()
        self.add_car("km", 20000)

    # ── Help ─────────────────────────────────────────────────────────────────

    @property
    def now(self) -> dt.datetime:
        return self.at.astimezone(TZ)

    @property
    def today(self) -> str:
        return self.now.date().isoformat()

    def _id(self, prefix: str) -> str:
        return f"{prefix}{next(self.ids)}"

    def _draw(self, data, section: str) -> str:
        return data.draw(st.sampled_from(sorted(self.state[section])))

    def _items_of(self, car_id: str) -> list[str]:
        return sorted(
            i for i, row in self.state["items"].items() if row["car_id"] == car_id
        )

    def _distances(self, car_id: str) -> dict[tuple[str, str], float]:
        """Each distance of a car but the computed ones, by its place."""
        state, car = self.state, self.state["cars"][car_id]
        out = {(car_id, "lead"): car["lead_distance"]}
        out[car_id, "odometer"] = car["odometer"]["value"]
        out[car_id, "offset"] = car["odometer"]["offset"]
        for index, row in enumerate(state["readings"][car_id]):
            out[car_id, f"reading {index}"] = row["value"]
        for item_id in self._items_of(car_id):
            item = state["items"][item_id]
            out[item_id, "interval"] = item["interval_distance"]
            out[item_id, "lead"] = item["lead_distance"]
            out[item_id, "start"] = (item["start"] or {}).get("reading")
        for service_id, service in state["services"].items():
            if service["car_id"] == car_id:
                out[service_id, "reading"] = service["reading"]
        return {k: v for k, v in out.items() if v is not None}

    def _remember(self, car_id: str) -> None:
        """Take the distances of a car as the ones that the user typed."""
        unit = self.state["cars"][car_id]["unit"]
        now = self._distances(car_id)
        self.metres = {k: v for k, v in self.metres.items() if k[0] != car_id}
        for key, value in now.items():
            self.metres[key] = units.convert(value, unit, "m")
        self.slack[car_id] = 0.0

    def _event(self, fired: list, *names: str) -> None:
        assert [name.removeprefix("car_keeper_") for name, _ in fired] == list(names)

    # ── Cars ─────────────────────────────────────────────────────────────────

    @rule(unit=st.sampled_from(["km", "mi"]), odometer=st.integers(0, 90000))
    def add_car(self, unit, odometer) -> None:
        if len(self.state["cars"]) > 2:
            return
        car = models.build_car(
            {"name": "Car", "odometer": odometer, "unit": unit},
            car_id=self._id("c"),
            today=self.today,
            default_unit="km",
        )
        car["odometer"] = readings.bound(car["odometer"], "manual", None)
        self.state["cars"][car["id"]] = car
        first = readings.reading(odometer, self.now.isoformat(), "manual", None)
        self.state["readings"][car["id"]] = [first]
        self._remember(car["id"])

    @rule(data=st.data())
    def delete_car(self, data) -> None:
        car_id = self._draw(data, "cars")
        items = self._items_of(car_id)
        services = [
            s for s, row in self.state["services"].items() if row["car_id"] == car_id
        ]
        for service_id in services:
            for done in self.state["services"][service_id]["hk_completions"].values():
                # Its task goes too, with its history.
                self.there.discard(done["ts"])
        others = {
            s: [r for r in self.state[s].values() if r["car_id"] != car_id]
            for s in ("items", "services")
        }
        fired = document.delete_car(self.state, car_id, origin="x")
        self._event(
            fired,
            *["item_removed"] * len(items),
            *["service_removed"] * len(services),
            "car_removed",
        )
        assert all(data["origin"] == "x" for _, data in fired)
        assert car_id not in self.state["cars"]
        assert car_id not in self.state["readings"]
        for section, rows in others.items():
            assert list(self.state[section].values()) == rows
        if not self.state["cars"]:
            self.add_car("mi", 100)

    @rule(data=st.data())
    def change_unit(self, data) -> None:
        car_id = self._draw(data, "cars")
        document.check_due(self.state, self.today)
        before = projections.car_summary(self.state, car_id, self.today)["items"]
        car = copy.deepcopy(self.state["cars"][car_id])
        unit = "mi" if car["unit"] == "km" else "km"
        document.change_unit(self.state, car, unit)
        assert self.state["cars"][car_id]["unit"] == unit
        # 1 change rounds each value 1 time.
        self.slack[car_id] += units.convert(1, "mi", "m")
        after = projections.car_summary(self.state, car_id, self.today)["items"]
        # The rounding can move a limit over its edge. That is a new status.
        moved = [i for i in after if after[i]["status"] != before[i]["status"]]
        fired = document.check_due(self.state, self.today) or []
        assert {d["item_id"] for _, d in fired} <= set(moved), "the same due point"
        for service in self.state["services"].values():
            if service["car_id"] == car_id:
                assert all(d["edit"] for d in service["hk_completions"].values())

    @rule(data=st.data(), drive=st.integers(0, 4000))
    def type_a_reading(self, data, drive) -> None:
        car_id = self._draw(data, "cars")
        odometer = self.state["cars"][car_id]["odometer"]
        outcome = readings.typed(
            odometer, odometer["value"] + drive, self.now.isoformat()
        )
        fired = document.write_reading(self.state, car_id, outcome, origin=None)
        self._event(fired, "odometer_updated")
        self._remember(car_id)

    @rule(data=st.data(), value=st.integers(0, 90000), offset=st.integers(0, 500))
    def correct_the_odometer(self, data, value, offset) -> None:
        car_id = self._draw(data, "cars")
        outcome = readings.corrected(
            self.state["cars"][car_id]["odometer"],
            value,
            self.now.isoformat(),
            offset=offset,
        )
        document.write_reading(self.state, car_id, outcome, origin=None)
        self._remember(car_id)

    @rule(data=st.data())
    def a_lower_sensor_value_is_no_reading(self, data) -> None:
        car_id = self._draw(data, "cars")
        odometer = self.state["cars"][car_id]["odometer"]
        if odometer["value"] < 1:
            return
        outcome = readings.from_entity(
            {**odometer, "offset": 0}, 0, "km", "km", self.now.isoformat()
        )
        rows = copy.deepcopy(self.state["readings"])
        outcome.odometer["offset"] = odometer["offset"]
        assert document.write_reading(self.state, car_id, outcome, origin=None) == []
        assert self.state["cars"][car_id]["odometer"]["lower"] == 0
        assert self.state["readings"] == rows

    # ── Jobs ─────────────────────────────────────────────────────────────────

    @rule(data=st.data(), kind=KINDS, start=st.sampled_from([None, "2026-09-10"]))
    def add_item(self, data, kind, start) -> None:
        car_id = self._draw(data, "cars")
        item = models.build_item(
            {"name": "Job", "last_date": start, **kind},
            item_id=self._id("i"),
            car=self.state["cars"][car_id],
            today=self.today,
        )
        self.state["items"][item["id"]] = item
        self._remember(car_id)

    @precondition(lambda self: self.state["items"])
    @rule(data=st.data())
    def delete_item(self, data) -> None:
        item_id = self._draw(data, "items")
        services = copy.deepcopy(self.state["services"])
        for service in services.values():
            done = service["hk_completions"].pop(item_id, None)
            if done:
                self.there.discard(done["ts"])
            service["items"] = [i for i in service["items"] if i != item_id]
        fired = document.delete_item(self.state, item_id, origin=None)
        self._event(fired, "item_removed")
        assert item_id not in self.state["items"]
        assert self.state["services"] == services

    @precondition(lambda self: self.state["items"])
    @rule(data=st.data())
    def forget_the_task(self, data) -> None:
        item = self.state["items"][self._draw(data, "items")]
        item["hk_task_id"] = "t"
        had = item["add_task"]
        fired = document.forget_task(self.state, item["id"], origin="home_keeper")
        self._event(fired, *["item_updated"] * had)
        assert item["hk_task_id"] is None and item["add_task"] is False

    # ── Service records ──────────────────────────────────────────────────────

    def _parts(self, parts: list) -> list[dict]:
        return [{"asset_id": "a", "part_id": p, "quantity": q} for p, q in parts]

    @precondition(lambda self: self.state["items"])
    @rule(
        data=st.data(),
        parts=PARTS,
        back=st.sampled_from([0, 0, 1, 60]),
        drive=st.sampled_from([None, -300, 0, 800]),
        is_synced=st.booleans(),
    )
    def log_service(self, data, parts, back, drive, is_synced) -> None:
        car_id = self.state["items"][self._draw(data, "items")]["car_id"]
        mine = st.sampled_from(self._items_of(car_id))
        value = self.state["cars"][car_id]["odometer"]["value"]
        reading = None if drive is None else max(0, value + drive)
        service_id = self._id("s")
        fired = document.log_service(
            self.state,
            car_id,
            {
                "items": data.draw(st.lists(mine, min_size=1, unique=True)),
                "parts_used": self._parts(parts),
                "date": (self.now.date() - dt.timedelta(days=back)).isoformat(),
                "reading": reading,
            },
            service_id=service_id,
            today=self.today,
            now=self.now.isoformat(),
            by="u",
        )
        is_higher = reading is not None and reading > value
        self._event(fired, "service_logged", *["odometer_updated"] * is_higher)
        if is_higher:
            assert self.state["cars"][car_id]["odometer"]["value"] == reading
            assert self.state["readings"][car_id][-1]["by"] == "u"
        self.used[service_id] = self._parts(parts)
        self._remember(car_id)
        if is_synced:
            self._complete(service_id)

    @precondition(lambda self: self.state["services"])
    @rule(data=st.data())
    def the_sync_completes_its_tasks(self, data) -> None:
        self._complete(self._draw(data, "services"))

    def _complete(self, service_id: str) -> None:
        service = self.state["services"][service_id]
        seen = history.completion_view(service)
        for item_id in service["items"]:
            held = service["hk_completions"].get(item_id)
            ts = held["ts"] if held else self._id("ts")
            self.there.add(ts)
            document.set_completion(
                self.state,
                service["id"],
                item_id,
                {"task_id": f"t-{item_id}", "ts": ts},
                seen=seen,
            )
            assert "edit" not in service["hk_completions"][item_id]

    @precondition(lambda self: self.state["services"])
    @rule(data=st.data(), is_gone=st.booleans())
    def a_service_changes_during_a_step(self, data, is_gone) -> None:
        service = self.state["services"][self._draw(data, "services")]
        if not service["items"] or service["hk_completions"]:
            return
        item_id = service["items"][0]
        seen = {**history.completion_view(service), "cost": -1}
        completion = {"task_id": f"t-{item_id}", "ts": self._id("ts")}
        self.there.add(completion["ts"])
        service_id = "gone" if is_gone else service["id"]
        document.set_completion(self.state, service_id, item_id, completion, seen=seen)
        if is_gone:
            assert self.state["sync"]["undo"][-1] == completion
        else:
            assert service["hk_completions"][item_id] == {**completion, "edit": True}

    @precondition(lambda self: self.state["services"])
    @rule(
        data=st.data(),
        change=st.sampled_from(
            [
                {"cost": 99.0},
                {"reading": None},
                {"reading": 12345.0},
                {"date": "2026-10-02"},
                {"shop": "Ann's garage"},
                {"parts_used": [{"asset_id": "a", "part_id": "oil", "quantity": 3}]},
                {"items": []},
                {},
            ]
        ),
        is_ours=st.booleans(),
    )
    def update_service(self, data, change, is_ours) -> None:
        service_id = self._draw(data, "services")
        old = copy.deepcopy(self.state["services"][service_id])
        if "items" in change and self._items_of(old["car_id"]):
            mine = st.sampled_from(self._items_of(old["car_id"]))
            change = {"items": data.draw(st.lists(mine, unique=True))}
        waiting = copy.deepcopy(self.state["sync"]["undo"])
        fired = document.update_service(
            self.state,
            service_id,
            change,
            today=self.today,
            origin=None if is_ours else "home_keeper",
        )
        new = self.state["services"][service_id]
        gone = [
            {"task_id": done["task_id"], "ts": done["ts"]}
            for i in old["items"]
            if i not in new["items"] and (done := old["hk_completions"].get(i))
        ]
        if not is_ours:
            # Home Keeper undid them already.
            self.there -= {done["ts"] for done in gone}
            gone = []
        assert self.state["sync"]["undo"] == waiting + gone
        if fired is None:
            assert new == old
            return
        self._event(fired, "service_updated")
        is_new = any(old[k] != new[k] for k in history.COMPLETION_FIELDS)
        for item_id, done in new["hk_completions"].items():
            had = old["hk_completions"][item_id]
            assert done == ({**had, "edit": True} if is_new else had)
        self.used[service_id] = new["parts_used"]
        self._remember(old["car_id"])

    @precondition(lambda self: self.state["services"])
    @rule(data=st.data(), is_ours=st.booleans())
    def delete_service(self, data, is_ours) -> None:
        service_id = self._draw(data, "services")
        done = self.state["services"][service_id]["hk_completions"].values()
        if not is_ours:
            self.there -= {d["ts"] for d in done}
        waiting = len(self.state["sync"]["undo"])
        fired = document.delete_service(
            self.state, service_id, origin=None if is_ours else "home_keeper"
        )
        self._event(fired, "service_removed")
        assert service_id not in self.state["services"]
        queued = len(self.state["sync"]["undo"]) - waiting
        assert queued == (len(done) if is_ours else 0)
        del self.used[service_id]

    # ── Time ─────────────────────────────────────────────────────────────────

    @rule(
        step=st.sampled_from(
            [dt.timedelta(minutes=40), dt.timedelta(days=9), dt.timedelta(days=45)]
        )
    )
    def time_passes(self, step) -> None:
        self.at += step

    @rule()
    def check_due(self) -> None:
        old = {
            i: copy.deepcopy(row["notified"]) for i, row in self.state["items"].items()
        }
        want = {}
        for car_id in self.state["cars"]:
            summary = projections.car_summary(self.state, car_id, self.today)
            for item_id, row in summary["items"].items():
                point = f"{row['distance_limit']}|{row['date_limit']}"
                if row["status"] == "ok":
                    assert (old[item_id] is None) or item_id in old
                elif old[item_id] != {"status": row["status"], "key": point}:
                    want[item_id] = {"soon": "due_soon", "overdue": "overdue"}[
                        row["status"]
                    ]
        fired = document.check_due(self.state, self.today) or []
        got = {d["item_id"]: n.removeprefix("car_keeper_item_") for n, d in fired}
        assert got == want
        assert document.check_due(self.state, self.today) is None

    # ── Invariants ───────────────────────────────────────────────────────────

    @invariant()
    def each_record_has_its_car(self) -> None:
        cars = set(self.state["cars"])
        assert set(self.state["readings"]) == cars
        for item in self.state["items"].values():
            assert item["car_id"] in cars
        for service in self.state["services"].values():
            assert service["car_id"] in cars
            assert set(service["items"]) <= set(self._items_of(service["car_id"]))
            assert set(service["hk_completions"]) <= set(service["items"])

    @invariant()
    def each_distance_is_the_typed_one(self) -> None:
        for car_id, car in self.state["cars"].items():
            for key, value in self._distances(car_id).items():
                real = units.convert(value, car["unit"], "m")
                assert abs(real - self.metres[key]) <= self.slack[car_id], key

    @invariant()
    def the_readings_are_in_order(self) -> None:
        for car_id, car in self.state["cars"].items():
            rows = self.state["readings"][car_id]
            times = [dt.datetime.fromisoformat(r["ts"]) for r in rows]
            assert times == sorted(times)
            assert rows[-1]["value"] == car["odometer"]["value"]

    @invariant()
    def last_done_follows_the_history(self) -> None:
        for item_id, item in self.state["items"].items():
            done = [s for s in self.state["services"].values() if item_id in s["items"]]
            if not done:
                assert item["last_done"] is None
                continue
            assert item["last_done"]["date"] == max(s["date"] for s in done)
            last = self.state["services"][item["last_done"]["service_id"]]
            assert last in done and last["date"] == item["last_done"]["date"]
            # Each car has a reading, so a distance limit is never lost.
            assert item["last_done"]["reading"] is not None
            if last["reading"] is not None:
                assert item["last_done"]["reading"] == last["reading"]
        assert not history.refresh(
            self.state["items"],
            self.state["services"],
            list(self.state["items"]),
            self.state["readings"],
        )

    @invariant()
    def the_stock_adds_up(self) -> None:
        total: dict[str, float] = {}
        for move in self.state["sync"]["stock"]:
            assert move["asset_id"] == "a" and move["delta"]
            total[move["part_id"]] = total.get(move["part_id"], 0) + move["delta"]
        for parts in self.used.values():
            for part in parts:
                total[part["part_id"]] = (
                    total.get(part["part_id"], 0) + part["quantity"]
                )
        assert not any(total.values())

    @invariant()
    def each_completion_has_a_place(self) -> None:
        held = [
            done["ts"]
            for service in self.state["services"].values()
            for done in service["hk_completions"].values()
        ]
        waiting = [entry["ts"] for entry in self.state["sync"]["undo"]]
        assert len(held) == len(set(held)) and len(waiting) == len(set(waiting))
        assert not set(held) & set(waiting)
        assert self.there <= {*held, *waiting}


DocumentMachine.TestCase.settings = STATEFUL
TestDocument = DocumentMachine.TestCase


def _state() -> dict:
    state = models.empty_state()
    state["cars"]["c"] = models.build_car(
        {"name": "Car", "odometer": 20000},
        car_id="c",
        today="2026-10-01",
        default_unit="km",
    )
    state["readings"]["c"] = []
    for item_id, kind in (
        ("i", {"interval_distance": 15000, "last_reading": 5500}),
        ("j", {"interval_months": 6}),
    ):
        state["items"][item_id] = models.build_item(
            {"name": item_id, **kind},
            item_id=item_id,
            car=state["cars"]["c"],
            today="2026-10-01",
        )
    return state


def test_a_job_that_leaves_a_service_is_undone() -> None:
    state = _state()
    common = {"today": "2026-10-05", "now": "2026-10-05T09:00:00+02:00"}
    done = {i: {"task_id": f"t-{i}", "ts": common["now"]} for i in ("i", "j")}
    document.log_service(
        state,
        "c",
        {"items": ["i", "j"]},
        service_id="s",
        hk_completions=done,
        **common,
    )
    document.update_service(state, "s", {"items": ["j"]}, today="2026-10-05")
    assert state["sync"]["undo"] == [done["i"]]
    assert state["services"]["s"]["hk_completions"] == {
        "j": {**done["j"], "edit": True}
    }


def test_a_change_of_the_unit_is_no_new_due_point() -> None:
    state = _state()
    state["items"]["i"]["start"]["reading"] = 5500.0
    ((name, data),) = document.check_due(state, "2026-10-02")
    assert name == "car_keeper_item_due_soon" and data["distance_limit"] == 20500
    document.change_unit(state, copy.deepcopy(state["cars"]["c"]), "mi")
    assert document.check_due(state, "2026-10-02") is None
    # A due point that did not fire yet still fires.
    state = _state()
    state["items"]["i"]["start"]["reading"] = 5500.0
    state["items"]["i"]["notified"] = {"status": "soon", "key": "9|None"}
    document.change_unit(state, copy.deepcopy(state["cars"]["c"]), "mi")
    assert len(document.check_due(state, "2026-10-02")) == 1


@pytest.mark.parametrize("items", [["i"], ["i", "j"]])
def test_an_undo_in_home_keeper_keeps_the_other_jobs(items) -> None:
    state = _state()
    common = {"today": "2026-10-05", "now": "2026-10-05T09:00:00+02:00"}
    done = {i: {"task_id": f"t-{i}", "ts": common["now"]} for i in items}
    document.log_service(
        state, "c", {"items": items}, service_id="s", hk_completions=done, **common
    )
    assert document.remove_completion(state, "t", common["now"], today="x") is None
    fired = document.remove_completion(
        state, "t-i", "2026-10-05T07:00:00+00:00", today=common["today"]
    )
    assert state["sync"]["undo"] == []
    if len(items) == 1:
        assert [n for n, _ in fired] == ["car_keeper_service_removed"]
        assert state["services"] == {}
        return
    assert [n for n, _ in fired] == ["car_keeper_service_updated"]
    service = state["services"]["s"]
    assert service["items"] == ["j"] and set(service["hk_completions"]) == {"j"}
    assert fired[0][1]["origin"] == "home_keeper"


def test_a_completion_of_no_job_and_a_change_of_no_service() -> None:
    state = _state()
    data = {"task_id": "t", "completed_at": "2026-10-05T09:00:00+02:00"}
    common = {"tz": TZ, "today": "2026-10-05"}
    row = {"service_id": "s", "now": "n"}
    assert document.log_completion(state, "no", data, **row, **common) is None
    assert document.change_completion(state, "s", "i", data, **common) is None
    assert document.log_completion(state, "i", data, **row, **common)
    # Home Keeper can write the same time with another offset.
    again = {**data, "completed_at": "2026-10-05T07:00:00+00:00"}
    row["service_id"] = "s2"
    assert document.log_completion(state, "i", again, **row, **common) is None
    assert document.change_completion(state, "s", "j", data, **common) is None
    assert state["services"]["s"]["items"] == ["i"]


def test_a_change_of_the_unit_keeps_a_new_due_date() -> None:
    """1 change of the car can convert the distances and move a due date."""
    state = _state()
    common = {"today": "2026-12-02", "now": "2026-12-02T09:00:00+01:00"}
    job = {"kind": "date", "due_date": "2026-12-15", "interval_months": 1}
    state["cars"]["c"]["lead_days"] = 10
    state["items"] = {
        "k": models.build_item(
            {"name": "K", **job},
            item_id="k",
            car=state["cars"]["c"],
            today="2026-10-01",
        )
    }
    document.log_service(state, "c", {"items": ["k"]}, service_id="s", **common)
    ((_, data),) = document.check_due(state, "2027-02-01")
    assert data["date_limit"] == "2026-12-15"
    car = {**copy.deepcopy(state["cars"]["c"]), "lead_days": 15}
    document.change_unit(state, car, "mi")
    ((_, data),) = document.check_due(state, "2027-02-01")
    assert data["date_limit"] == "2027-01-15"
