"""A model test of the full document (``document.py``).

A Hypothesis state machine adds, edits and deletes cars, jobs and service records, types
and corrects readings, changes the settings, the unit and the warning window, moves and
edits Home Keeper completions, imports a backup, lets days pass and runs the due check.
The times have the local offset, and the clock starts near the end of summer time.

The model keeps what it needs in its own way: the distances in meters, the parts that
the services used, and the due points that fired. After each step:

- Each record has its car, and a service has no job that is gone.
- A load repairs nothing.
- An import takes each export, in the same home and in an empty one.
- The settings are the ones that the admin gave, by starter job and key.
- Each distance is the one that the user typed, in the unit of its car now.
- The readings are in time order, and the last one is the odometer. So the odometer
  follows each edit and delete of a service.
- The reading of a service is there only with its service.
- ``last_done`` follows from the history.
- The stock queue adds up to the parts of the services.
- Each Home Keeper completion is on its service, in the undo queue, or gone.
- A due point fires 1 event, also after a change of the unit.
- A job is due soon at most a quarter of its interval before its limit, or inside its
  own warning window.
"""

from __future__ import annotations

import copy
import datetime as dt
import itertools
from zoneinfo import ZoneInfo

import ex.document as document
import ex.history as history
import ex.import_export as import_export
import ex.models as models
import ex.projections as projections
import ex.readings as readings
import ex.records as records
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
CAR_CHANGES = st.sampled_from(
    [
        {"name": "New name"},
        {"lead_days": 10},
        {"lead_days": 90},
        {"lead_distance": 50},
        {"lead_distance": 9000},
        {"odometer_source": "entity", "odometer_entity_id": "sensor.a"},
        {"odometer_source": "entity", "odometer_entity_id": "sensor.b"},
        {"odometer_source": "manual"},
        {},
    ]
)
ITEM_CHANGES = st.sampled_from(
    [
        {"name": "Oil"},
        {"interval_distance": 6000},
        {"interval_distance": None, "interval_months": 3},
        {"lead_distance": 2000, "lead_days": 60},
        {"lead_distance": None, "lead_days": None},
        {"enabled": False},
        {"parts": [{"asset_id": "a", "part_id": "oil", "quantity": 1}]},
        {"last_done": None, "car_id": "x"},
        {},
    ]
)
STARTERS = st.lists(
    st.sampled_from(["engine_oil", "tire_rotation", "registration"]), unique=True
)
#: The dates of the date jobs. A starter date job with no date is not added.
DUE_DATES = st.sampled_from([{}, {"registration": "2026-12-15"}])
OVERRIDES = st.dictionaries(
    st.sampled_from(["engine_oil", "wipers"]),
    st.none()
    | st.fixed_dictionaries(
        {},
        optional={
            "km": st.sampled_from([None, 9000, 12000]),
            "months": st.sampled_from([None, 6]),
            "enabled": st.booleans(),
        },
    ),
)
PARTS = st.sampled_from([[], [("filter", 1)], [("oil", 2), ("filter", 1)]])


def _marked(done: dict, old: dict, new: dict) -> dict:
    """The completion *done* after its service went from *old* to *new*."""
    if all(old[k] == new[k] for k in history.COMPLETION_FIELDS):
        return done
    if old["cost"] in (None, new["cost"]):
        return {**done, "edit": True}
    return {"old_cost": old["cost"], **done, "edit": True}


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
        #: The parts of imported services. They took nothing from the stock.
        self.free: list[dict] = []
        #: The settings that the admin gave, by starter job and key.
        self.overrides: dict[tuple[str, str], object] = {}
        #: The Home Keeper completions that Home Keeper has.
        self.there: set[str] = set()
        self.add_car("km", 20000, [], {}, False)

    # ── Help ─────────────────────────────────────────────────────────────────

    @property
    def now(self) -> dt.datetime:
        return self.at.astimezone(TZ)

    @property
    def today(self) -> str:
        return self.now.date().isoformat()

    def _tick(self) -> None:
        """2 readings never have the same time."""
        self.at += dt.timedelta(seconds=1)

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

    def _service_event(
        self, fired: list, name: str, service_id: str, old: dict
    ) -> None:
        """*fired* has *name*, and an event for each record that followed the change.

        The odometer can move. A reading that Car Keeper took from it then moves too, in
        another service or in the start of a job. *old* is the document before.
        """
        car_id = old["services"][service_id]["car_id"]
        before = old["cars"][car_id]["odometer"]
        after = self.state["cars"][car_id]["odometer"]
        is_moved = (after["value"], after["updated"]) != (
            before["value"],
            before["updated"],
        )
        filled = [
            i
            for i, row in self.state["services"].items()
            if i != service_id and row["reading"] != old["services"][i]["reading"]
        ]
        starts = [
            i
            for i, row in self.state["items"].items()
            if row["start"] != old["items"][i]["start"]
        ]
        self._event(
            fired,
            name,
            *["odometer_updated"] * is_moved,
            *["service_updated"] * len(filled),
            *["item_updated"] * len(starts),
        )
        for i in filled:
            assert old["services"][i]["reading_filled"] is True
            for done in self.state["services"][i]["hk_completions"].values():
                assert done["edit"] is True
        for i in starts:
            assert old["items"][i]["start"]["done"] is False
        if is_moved:
            last = self.state["readings"][car_id][-1]
            assert fired[1][1]["value"] == last["value"]
            assert fired[1][1]["source"] == last["source"]
            assert after["lower"] is None
        else:
            assert after == before

    def _event(self, fired: list, *names: str) -> None:
        assert [name.removeprefix("car_keeper_") for name, _ in fired] == list(names)

    # ── Cars ─────────────────────────────────────────────────────────────────

    @rule(
        unit=st.sampled_from(["km", "mi"]),
        odometer=st.integers(0, 90000),
        starter=STARTERS,
        dates=DUE_DATES,
        has_sensor=st.booleans(),
    )
    def add_car(self, unit, odometer, starter, dates, has_sensor) -> None:
        if len(self.state["cars"]) > 2:
            return
        car_id = self._id("c")
        # An import finds a car by its name, so each car has its own.
        data = {"name": f"Car {car_id}", "odometer": odometer, "unit": unit}
        if has_sensor:
            data.update(odometer_source="entity", odometer_entity_id="sensor.a")
        fired = document.add_car(
            self.state,
            data,
            car_id=car_id,
            new_id=lambda: self._id("i"),
            today=self.today,
            now=self.now.isoformat(),
            starter=starter,
            names={t: f"Starter {t}" for t in starter},
            due_dates=dates,
            by="u",
            origin="x",
        )
        starter = [t for t in starter if t != "registration" or dates]
        self._event(
            fired, "car_added", *["item_added"] * len(starter), "odometer_updated"
        )
        assert all(data["origin"] == "x" for _, data in fired)
        car = self.state["cars"][car_id]
        assert car["unit"] == unit
        assert car["odometer"]["source"] == ("entity" if has_sensor else "manual")
        assert car["odometer"]["updated"] == self.now.isoformat()
        (first,) = self.state["readings"][car_id]
        assert (first["source"], first["by"]) == ("manual", "u")
        self._check_starters(self._items_of(car_id), starter)
        self._remember(car_id)

    def _check_starters(self, item_ids: list[str], starter: list[str]) -> None:
        """Each starter job counts from the odometer of today."""
        items = [self.state["items"][i] for i in item_ids]
        assert sorted(i["template_id"] for i in items) == sorted(starter)
        for item in items:
            odometer = self.state["cars"][item["car_id"]]["odometer"]["value"]
            assert item["name"] == f"Starter {item['template_id']}"
            assert item["start"] == {
                "date": self.today,
                "reading": odometer,
                "done": False,
            }

    @rule(data=st.data(), starter=STARTERS, dates=DUE_DATES)
    def apply_templates(self, data, starter, dates) -> None:
        car_id = self._draw(data, "cars")
        before = self._items_of(car_id)
        if any(self.state["items"][i]["template_id"] for i in before):
            return
        fired = document.apply_templates(
            self.state,
            car_id,
            starter,
            new_id=lambda: self._id("i"),
            today=self.today,
            names={t: f"Starter {t}" for t in starter},
            due_dates=dates,
        )
        starter = [t for t in starter if t != "registration" or dates]
        self._event(fired, *["item_added"] * len(starter))
        new = [i for i in self._items_of(car_id) if i not in before]
        self._check_starters(new, starter)
        self._remember(car_id)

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
            self.add_car("mi", 100, [], {}, False)

    @rule(data=st.data(), change=CAR_CHANGES, unit=st.sampled_from(["km", "mi", None]))
    def update_car(self, data, change, unit) -> None:
        car_id = self._draw(data, "cars")
        if "name" in change:
            change = {"name": f"New name {car_id}"}
        document.check_due(self.state, self.today)
        before = projections.car_summary(self.state, car_id, self.today)["items"]
        old = copy.deepcopy(self.state["cars"][car_id])
        was_told = copy.deepcopy(self.state["cars"])
        document_before = copy.deepcopy(self.state)
        with pytest.raises(models.CarKeeperError):
            document.update_car(self.state, car_id, {**change, "unit": "parsec"})
        assert self.state == document_before

        fired = document.update_car(
            self.state, car_id, {**change, "unit": unit}, origin="x"
        )
        new = self.state["cars"][car_id]
        is_converted = unit not in (None, old["unit"])
        odometer = new["odometer"]
        is_bound = "odometer_source" in change and (
            (odometer["source"], odometer["entity_id"])
            != (old["odometer"]["source"], old["odometer"]["entity_id"])
            or (odometer["source"] == "manual" and old["odometer"]["lower"] is not None)
        )
        expected = {
            k
            for k, v in change.items()
            if k in ("name", "lead_days", "lead_distance") and old[k] != v
        }
        expected |= {"odometer"} if is_bound else set()
        expected |= {"unit"} if is_converted else set()
        if not expected:
            assert fired is None and self.state == document_before
            return
        self._event(fired, "car_updated")
        assert fired[0][1]["changed_fields"] == sorted(expected)
        assert new["unit"] == (unit if is_converted else old["unit"])
        if is_bound:
            assert odometer["source"] == change["odometer_source"]
            assert odometer["entity_id"] == change.get("odometer_entity_id")
            assert odometer["lower"] is None
        if "lead_distance" in expected:
            # The user types it in the unit that the car had.
            typed = units.convert(change["lead_distance"], old["unit"], "m")
            self.metres[car_id, "lead"] = typed
        if is_converted:
            # 1 change rounds each value 1 time.
            self.slack[car_id] += units.convert(1, "mi", "m")
            for service in self.state["services"].values():
                if service["car_id"] == car_id:
                    assert all(d["edit"] for d in service["hk_completions"].values())
        del was_told[car_id]
        assert was_told.items() <= self.state["cars"].items()
        # The rounding can move a limit over its edge, and the window can give a job
        # another status or due date. No other job fires again.
        after = projections.car_summary(self.state, car_id, self.today)["items"]
        want = {
            i
            for i, row in after.items()
            if row["status"] != "ok"
            and (row["status"], row["date_limit"])
            != (before[i]["status"], before[i]["date_limit"])
        }
        fired = document.check_due(self.state, self.today) or []
        assert {d["item_id"] for _, d in fired} == want, "the same due point"

    @rule(data=st.data(), drive=st.integers(0, 4000))
    def type_a_reading(self, data, drive) -> None:
        self._tick()
        car_id = self._draw(data, "cars")
        odometer = self.state["cars"][car_id]["odometer"]
        outcome = readings.typed(
            odometer, odometer["value"] + drive, self.now.isoformat()
        )
        fired = document.write_reading(self.state, car_id, outcome, origin=None)
        self._event(fired, "odometer_updated")
        self._remember(car_id)

    @rule(
        data=st.data(),
        value=st.none() | st.integers(0, 90000),
        offset=st.none() | st.integers(0, 500),
    )
    def correct_the_odometer(self, data, value, offset) -> None:
        self._tick()
        car_id = self._draw(data, "cars")
        old = copy.deepcopy(self.state)
        before = old["cars"][car_id]["odometer"]

        def correct() -> list | None:
            now = self.now.isoformat()
            return document.correct_odometer(
                self.state, car_id, value, now=now, offset=offset, by="u", origin="x"
            )

        if value is None and offset is None:
            with pytest.raises(models.CarKeeperError):
                correct()
            assert self.state == old
            return
        fired = correct()
        after = self.state["cars"][car_id]["odometer"]
        assert after["offset"] == (before["offset"] if offset is None else offset)
        assert after["lower"] is None
        if value is not None:
            self._event(fired, "odometer_updated")
            last = self.state["readings"][car_id][-1]
            assert (last["value"], last["source"]) == (value, "correction")
            assert after["value"] == value
        else:
            # An offset alone keeps the value and the readings.
            assert self.state["readings"] == old["readings"]
            assert {**after, "offset": 0, "lower": None} == {
                **before,
                "offset": 0,
                "lower": None,
            }
            if after == before:
                assert fired is None and self.state == old
            else:
                self._event(fired, "car_updated")
                assert fired[0][1]["changed_fields"] == ["odometer"]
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
        item_id = self._id("i")
        fired = document.add_item(
            self.state,
            car_id,
            {"name": f"Job {item_id}", "last_date": start, **kind},
            item_id=item_id,
            today=self.today,
        )
        self._event(fired, "item_added")
        assert self.state["items"][item_id]["car_id"] == car_id
        self._remember(car_id)

    @precondition(lambda self: self.state["items"])
    @rule(data=st.data(), change=ITEM_CHANGES)
    def update_item(self, data, change) -> None:
        item_id = self._draw(data, "items")
        if "name" in change:
            change = {"name": f"New name {item_id}"}
        old = copy.deepcopy(self.state)
        fired = document.update_item(self.state, item_id, change, origin="x")
        new = self.state["items"][item_id]
        changed = sorted(k for k, v in new.items() if old["items"][item_id][k] != v)
        assert set(changed) <= set(change)
        if not changed:
            assert fired is None and self.state == old
            return
        self._event(fired, "item_updated")
        assert fired[0][1]["changed_fields"] == changed and fired[0][1]["origin"] == "x"
        old["items"][item_id] = new
        assert self.state == old, "1 job changes"
        self._remember(new["car_id"])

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
        self._tick()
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
            assert service["hk_completions"][item_id] == {
                **completion,
                "edit": True,
                "old_cost": -1,
            }

    @precondition(lambda self: self.state["services"])
    @rule(
        data=st.data(),
        change=st.sampled_from(
            [
                {"cost": 99.0},
                {"reading": None},
                {"reading": 12345.0},
                {"reading": 120000.0},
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
        before = copy.deepcopy(self.state)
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
        self._service_event(fired, "service_updated", service_id, before)
        for item_id, done in new["hk_completions"].items():
            had = old["hk_completions"][item_id]
            assert done == _marked(had, old, new)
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
        car_id = self.state["services"][service_id]["car_id"]
        before = copy.deepcopy(self.state)
        fired = document.delete_service(
            self.state, service_id, origin=None if is_ours else "home_keeper"
        )
        self._service_event(fired, "service_removed", service_id, before)
        assert service_id not in self.state["services"]
        queued = len(self.state["sync"]["undo"]) - waiting
        assert queued == (len(done) if is_ours else 0)
        del self.used[service_id]
        self._remember(car_id)

    @precondition(
        lambda self: any(s["hk_completions"] for s in self.state["services"].values())
    )
    @rule(
        data=st.data(),
        back=st.sampled_from([None, 0, 2, 40]),
        values=st.sampled_from(
            [{}, {"cost": 7}, {"note": "From Home Keeper"}, {"reading": 1234}]
        ),
    )
    def a_completion_changes_in_home_keeper(self, data, back, values) -> None:
        held = [
            (service_id, item_id)
            for service_id, service in self.state["services"].items()
            for item_id in service["hk_completions"]
        ]
        service_id, item_id = data.draw(st.sampled_from(held))
        old = copy.deepcopy(self.state["services"][service_id])
        mine = old["hk_completions"][item_id]
        ts = mine["ts"]
        before = copy.deepcopy(self.state)
        if back is not None:
            # A move to a time that no other completion has.
            when = self.now - dt.timedelta(days=back, microseconds=next(self.ids) + 1)
            ts = when.isoformat()
            self.there = self.there - {mine["ts"]} | {ts}
        fired = document.change_completion(
            self.state,
            service_id,
            item_id,
            {"task_id": mine["task_id"], "completed_at": ts, **values},
            tz=TZ,
            today=self.today,
        )
        new = self.state["services"][service_id]
        done = new["hk_completions"][item_id]
        assert (done["task_id"], done["ts"]) == (mine["task_id"], ts)
        if mine.get("edit"):
            # The change of the user is not in Home Keeper yet, so it wins.
            assert history.completion_view(new) == history.completion_view(old)
            assert fired == [] and done["edit"] is True
            return
        if fired:
            self._service_event(fired, "service_updated", service_id, before)
        assert new["notes"] == values.get("note", "")
        if back is not None:
            assert new["date"] == when.date().isoformat()
        # The sync writes a reading that Home Keeper does not have.
        has_lost = self.state["items"][item_id]["interval_distance"] is not None and (
            old["reading"] is not None and "reading" not in values
        )
        is_cleared = old["reading"] is not None and new["reading"] is None
        assert done.get("edit", False) == (has_lost or is_cleared)
        for other, entry in new["hk_completions"].items():
            if other != item_id:
                had = old["hk_completions"][other]
                assert entry == _marked(had, old, new)
        self._remember(old["car_id"])

    # ── Settings ─────────────────────────────────────────────────────────────

    @rule(changes=OVERRIDES, unit=st.sampled_from([None, "km", "mi"]))
    def set_settings(self, changes, unit) -> None:
        old = copy.deepcopy(self.state)
        data = {"templates": changes, **({"unit": unit} if unit else {})}
        # A starter job must have an interval, or no car can get it.
        built_in = {"engine_oil": (15000, 12), "wipers": (None, 12)}
        for job, override in changes.items():
            given = {k: v for (j, k), v in self.overrides.items() if j == job}
            row = dict(zip(("km", "months"), built_in[job], strict=True))
            row |= given | override if override else {}
            if row["km"] is None and row["months"] is None:
                with pytest.raises(models.CarKeeperError, match="interval_required"):
                    document.set_settings(self.state, data)
                assert self.state == old
                return
        fired = document.set_settings(self.state, data, origin="x")
        for job, override in changes.items():
            if override is None:
                self.overrides = {
                    k: v for k, v in self.overrides.items() if k[0] != job
                }
            for key, value in (override or {}).items():
                self.overrides[job, key] = value
        new = self.state["settings"]
        assert {
            (job, key): value
            for job, override in new["templates"].items()
            for key, value in override.items()
        } == self.overrides
        assert new["unit"] == (unit or old["settings"]["unit"])
        changed = sorted(k for k, v in new.items() if old["settings"][k] != v)
        assert {**self.state, "settings": None} == {**old, "settings": None}
        if not changed:
            assert fired is None
            return
        self._event(fired, "settings_updated")
        assert fired[0][1]["changed_fields"] == changed

    # ── Import ───────────────────────────────────────────────────────────────

    @rule(
        data=st.data(),
        what=st.sampled_from(
            ["nothing", "car", "item", "service", "edit", "jobs", "reading"]
        ),
    )
    def a_backup_comes_back(self, data, what) -> None:
        """Export, change 1 thing, and import: each record of the backup is there."""
        backup = import_export.export_document(self.state, "1")
        if what == "car":
            self.delete_car(data)
        elif what == "item" and self.state["items"]:
            self.delete_item(data)
        elif what == "service" and self.state["services"]:
            self.delete_service(data, True)
        elif what in ("edit", "jobs", "reading") and self.state["services"]:
            service_id = self._draw(data, "services")
            mine = self._items_of(self.state["services"][service_id]["car_id"])
            change = {
                "edit": {"cost": 55.0},
                "jobs": {"items": mine},
                "reading": {"reading": 777.0},
            }[what]
            document.update_service(self.state, service_id, change, today=self.today)
            self._complete(service_id)
        before = copy.deepcopy(self.state["services"])
        waiting = copy.deepcopy(self.state["sync"])
        plan = import_export.plan_import(
            self.state,
            backup,
            entity_ids={"sensor.a", "sensor.b"},
            today=self.today,
        )
        assert plan["report"]["ok"]
        fired = document.import_plan(self.state, plan, origin="x")
        self._event(fired, "data_imported")
        assert fired[0][1]["origin"] == "x"
        after = import_export.export_document(self.state, "1")["data"]
        if what in ("reading", "service"):
            # An odometer that goes back forgets the lower value of its sensor.
            for car in (*after["cars"], *backup["data"]["cars"]):
                car["odometer"]["lower"] = None
        for section in ("cars", "items", "services"):
            rows = {r["id"]: r for r in after[section]}
            assert all(rows[r["id"]] == r for r in backup["data"][section])
        for car_id, rows in backup["data"]["readings"].items():
            # A service that a wrong reading hid can have its own reading now.
            more = [r for r in after["readings"][car_id] if r not in rows]
            assert all(r in after["readings"][car_id] for r in rows)
            assert {r["source"] for r in more} <= {"service"}
        undone = []
        for service_id, new in self.state["services"].items():
            old = before.get(service_id)
            if old is None:
                # Its parts are history, if the stock has them back.
                if service_id not in self.used:
                    self.free += new["parts_used"]
                self.used[service_id] = new["parts_used"]
                continue
            for item_id, done in old["hk_completions"].items():
                if item_id not in new["items"]:
                    undone.append({"task_id": done["task_id"], "ts": done["ts"]})
                else:
                    now = new["hk_completions"][item_id]
                    assert now == _marked(done, old, new)
        assert self.state["sync"]["stock"] == waiting["stock"]
        assert self.state["sync"]["undo"] == waiting["undo"] + undone
        for car_id in self.state["cars"]:
            self._remember(car_id)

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
    def a_load_repairs_nothing(self) -> None:
        assert records.repair(self.state, self.today) == (self.state, [])

    @invariant()
    def each_export_can_be_imported(self) -> None:
        """In the same home it changes nothing. An empty home gets each record."""
        backup = import_export.export_document(self.state, "1")
        for home in (self.state, models.empty_state()):
            plan = import_export.plan_import(
                home, backup, entity_ids={"sensor.a", "sensor.b"}, today=self.today
            )
            assert plan["report"]["problems"] == []
            new = import_export.apply_plan(home, plan)
            assert import_export.export_document(new, "1") == backup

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
            assert rows[-1]["ts"] == car["odometer"]["updated"]

    @invariant()
    def a_filled_reading_is_the_odometer_of_its_time(self) -> None:
        """A wrong odometer leaves no copy in a service."""
        for service in self.state["services"].values():
            if not service.get("reading_filled"):
                continue
            logged = dt.datetime.fromisoformat(service["logged"])
            known = [
                r["value"]
                for r in self.state["readings"][service["car_id"]]
                if dt.datetime.fromisoformat(r["ts"]) <= logged
            ]
            assert service["reading"] == known[-1]

    @invariant()
    def each_reading_of_a_service_has_its_service(self) -> None:
        for car_id, rows in self.state["readings"].items():
            known = {
                (s["logged"], s["reading"])
                for s in self.state["services"].values()
                if s["car_id"] == car_id
            }
            stored = [(r["ts"], r["value"]) for r in rows if r["source"] == "service"]
            assert set(stored) <= known and len(stored) == len(set(stored))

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
            if last["reading"] is not None:
                assert item["last_done"]["reading"] == last["reading"]
            elif item["last_done"]["reading"] is None:
                # A distance limit goes only when the car has no reading by that day.
                rows = self.state["readings"][item["car_id"]]
                assert rows[0]["ts"][:10] > last["date"] or any(
                    r["source"] == "correction" for r in rows
                )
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
        for part in self.free:
            total[part["part_id"]] -= part["quantity"]
        assert not any(total.values())

    @invariant()
    def the_warning_window_is_short(self) -> None:
        for car_id, car in self.state["cars"].items():
            odometer = car["odometer"]["value"]
            summary = projections.car_summary(self.state, car_id, self.today)
            for item_id, row in summary["items"].items():
                item = self.state["items"][item_id]
                interval = item["interval_distance"]
                is_other = interval is None or item["interval_months"] is not None
                if is_other or not item["enabled"]:
                    continue
                window = item["lead_distance"]
                if window is None:
                    window = min(car["lead_distance"], interval / 4)
                if row["distance_limit"] is None:
                    # No reading is known for the day that the job counts from.
                    assert row["status"] == "ok"
                    continue
                left = row["distance_limit"] - odometer
                status = "overdue" if left <= 0 else "soon" if left <= window else "ok"
                assert row["status"] == status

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


def test_a_service_from_home_keeper_drops_the_old_due_date() -> None:
    """An undo of it makes the task due at once, so the sync must send the date."""
    state = _state()
    state["items"]["i"]["hk_due"] = {"task_id": "t", "date": "2026-10-09"}
    data = {"task_id": "t", "completed_at": "2026-10-05T09:00:00+02:00"}
    common = {"tz": TZ, "today": "2026-10-05"}
    assert document.log_completion(state, "i", data, service_id="s", now="n", **common)
    assert state["items"]["i"]["hk_due"] is None


def test_a_completion_knows_the_cost_that_home_keeper_has() -> None:
    """Until the sync sends the new one, also after more changes on each side."""
    state = _state()
    common = {"today": "2026-10-05"}
    done = {"task_id": "t", "ts": "2026-10-05T09:00:00+02:00"}
    document.log_service(
        state,
        "c",
        {"items": ["i"], "cost": 10.0},
        service_id="s",
        now="n",
        hk_completions={"i": done},
        **common,
    )
    for cost in (20.0, 30.0):
        document.update_service(state, "s", {"cost": cost}, **common)
        held = state["services"]["s"]["hk_completions"]["i"]
        assert held == {**done, "edit": True, "old_cost": 10.0}
    data = {"task_id": "t", "completed_at": done["ts"], "note": "Own", "cost": 10.0}
    document.change_completion(state, "s", "i", data, tz=TZ, **common)
    held = state["services"]["s"]["hk_completions"]["i"]
    assert held["edit"] is True and held["old_cost"] == 10.0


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


def test_a_change_of_a_start_changes_the_due_point_of_its_job() -> None:
    state = _state()
    item = state["items"]["i"]
    old = copy.deepcopy(item["start"])
    assert document.change_start(state, "gone", old) is None
    assert document.change_start(state, "i", old) is None
    new = {**old, "date": "2025-12-01", "done": True}
    ((name, data),) = document.change_start(state, "i", new, origin="home_keeper")
    assert name == "car_keeper_item_updated"
    assert data["changed_fields"] == ["start"] and data["origin"] == "home_keeper"
    assert state["items"]["i"]["start"] == new


def test_a_move_that_waits_is_undone_at_its_2_times() -> None:
    state = _state()
    document.log_service(
        state,
        "c",
        {"items": ["i"]},
        service_id="s",
        today="2026-10-05",
        now="2026-10-05T09:00:00+02:00",
        hk_completions={"i": {"task_id": "t", "ts": "b", "was": "a"}},
    )
    document.delete_service(state, "s")
    assert state["sync"]["undo"] == [
        {"task_id": "t", "ts": "b"},
        {"task_id": "t", "ts": "a"},
    ]


def test_a_new_job_takes_the_reading_of_its_last_date() -> None:
    state = _state()
    car = state["cars"]["c"]
    state["readings"]["c"] = [
        {"ts": "2025-03-01T10:00:00+00:00", "value": 4000.0, "source": "manual"}
    ]
    for n, (date, reading) in enumerate([("2025-04-01", 4000.0), ("2025-01-01", None)]):
        data = {"name": "New", "interval_distance": 5000, "last_date": date}
        document.add_item(state, car["id"], data, item_id=f"n{n}", today="2026-03-01")
        assert state["items"][f"n{n}"]["start"]["reading"] == reading


def test_a_completion_that_waits_needs_no_save() -> None:
    state = _state()
    common = {"today": "2026-10-05", "now": "2026-10-05T09:00:00+02:00"}
    document.log_service(state, "c", {"items": ["i"]}, service_id="s", **common)
    done = {"task_id": "t", "ts": common["now"]}
    assert not document.set_completion(state, "s", "i", {**done, "open": True})
    assert state["services"]["s"]["hk_completions"]["i"]["open"] is True
    assert document.set_completion(state, "s", "i", done) is True
    # A job that is gone gets an undo, which needs a save.
    assert document.set_completion(state, "s", "j", {**done, "open": True}) is True
    assert state["sync"]["undo"] == [done]


#: Readings of a car at 41,000 km, and a service with a 0 too many.
_TRUE, _WRONG = 41800.0, 418000.0


def _log(state: dict, service_id: str, hour: int, **data) -> list:
    return document.log_service(
        state,
        "c",
        {"items": ["i"], **data},
        service_id=service_id,
        today="2026-10-05",
        now=f"2026-10-05T{hour:02}:00:00+02:00",
        by="u",
    )


def _odometer_state(value: float | None = 41000.0) -> dict:
    """A car with 1 typed reading, or with none."""
    state = _state()
    odometer = state["cars"]["c"]["odometer"]
    odometer["value"] = None
    if value is not None:
        outcome = readings.typed(odometer, value, "2026-10-01T09:00:00+02:00", by="u")
        document.write_reading(state, "c", outcome, origin=None)
    return state


def _names(fired: list) -> list[str]:
    return [name.removeprefix("car_keeper_") for name, _ in fired]


def test_a_correction_of_a_service_corrects_the_odometer() -> None:
    state = _odometer_state()
    _log(state, "s", 9, reading=_WRONG)
    state["cars"]["c"]["odometer"]["lower"] = 41801.0
    fired = document.update_service(
        state, "s", {"reading": _TRUE}, today="2026-10-06", origin="x"
    )
    assert _names(fired) == ["service_updated", "odometer_updated"]
    assert fired[1][1]["value"] == _TRUE and fired[1][1]["source"] == "service"
    assert fired[1][1]["origin"] == "x"
    odometer = state["cars"]["c"]["odometer"]
    assert (odometer["value"], odometer["lower"]) == (_TRUE, None)
    assert odometer["updated"] == "2026-10-05T09:00:00+02:00"
    assert state["readings"]["c"][1:] == [
        {
            "ts": "2026-10-05T09:00:00+02:00",
            "value": _TRUE,
            "source": "service",
            "by": "u",
        }
    ]
    # A change of another field leaves the odometer alone.
    fired = document.update_service(state, "s", {"cost": 5.0}, today="2026-10-06")
    assert _names(fired) == ["service_updated"]


def test_a_delete_of_a_service_takes_its_reading_away() -> None:
    state = _odometer_state()
    _log(state, "s", 9, reading=_WRONG)
    fired = document.delete_service(state, "s", origin="x")
    assert _names(fired) == ["service_removed", "odometer_updated"]
    assert fired[1][1]["value"] == 41000 and fired[1][1]["source"] == "manual"
    assert fired[1][1]["origin"] == "x"
    odometer = state["cars"]["c"]["odometer"]
    assert odometer["value"] == 41000
    assert odometer["updated"] == "2026-10-01T09:00:00+02:00"
    assert len(state["readings"]["c"]) == 1


def test_a_car_with_no_other_reading_has_no_odometer_again() -> None:
    state = _odometer_state(None)
    _log(state, "s", 9, reading=_WRONG)
    fired = document.update_service(state, "s", {"reading": None}, today="2026-10-06")
    assert _names(fired) == ["service_updated", "odometer_updated"]
    assert fired[1][1]["value"] is None and fired[1][1]["source"] is None
    odometer = state["cars"]["c"]["odometer"]
    assert (odometer["value"], odometer["updated"]) == (None, None)
    assert state["readings"]["c"] == []


def test_a_newer_reading_stays_the_odometer() -> None:
    """An admin corrected the odometer after the wrong service."""
    state = _odometer_state()
    _log(state, "s", 9, reading=_WRONG)
    now = "2026-10-05T10:00:00+02:00"
    document.correct_odometer(state, "c", 41900.0, now=now)
    odometer = copy.deepcopy(state["cars"]["c"]["odometer"])
    fired = document.delete_service(state, "s")
    assert _names(fired) == ["service_removed"]
    assert state["cars"]["c"]["odometer"] == odometer
    assert [r["value"] for r in state["readings"]["c"]] == [41000, 41900]


def test_a_service_that_the_wrong_one_hid_moves_the_odometer() -> None:
    state = _odometer_state()
    _log(state, "s", 9, reading=_WRONG)
    _log(state, "true", 10, reading=41900.0)
    _log(state, "filled", 11)
    _log(state, "low", 12, reading=100.0)
    document.delete_service(state, "s")
    assert state["cars"]["c"]["odometer"]["value"] == 41900
    assert [(r["value"], r["ts"][11:13]) for r in state["readings"]["c"]] == [
        (41000, "09"),
        (41900, "10"),
    ]


def test_the_copies_of_a_wrong_odometer_go_back_too() -> None:
    """A job that counts from 418,000 km is never due."""
    state = _odometer_state()
    _log(state, "s", 9, reading=_WRONG)
    done = {"j": {"task_id": "t", "ts": "x"}}
    _log(state, "filled", 10, items=["j"])
    state["services"]["filled"]["hk_completions"] = done
    car = state["cars"]["c"]
    for item_id, data in (
        ("new", {"interval_months": 1}),
        ("given", {"interval_months": 1, "last_date": "2026-10-05"}),
    ):
        state["items"][item_id] = models.build_item(
            {"name": item_id, **data}, item_id=item_id, car=car, today="2026-10-05"
        )
    _log(state, "typed", 11, items=["i"], reading=_WRONG + 5)
    fired = document.update_service(
        state, "s", {"reading": _TRUE}, today="2026-10-06", origin="x"
    )
    assert _names(fired) == ["service_updated", "service_updated", "item_updated"]
    assert all(data["origin"] == "x" for _, data in fired)
    assert fired[1][1]["service_id"] == "filled"
    assert fired[1][1]["changed_fields"] == ["reading"]
    assert fired[2][1]["item_id"] == "new"
    assert fired[2][1]["changed_fields"] == ["start"]
    service = state["services"]["filled"]
    assert service["reading"] == _TRUE and service["reading_filled"] is True
    assert service["hk_completions"]["j"]["edit"] is True
    assert state["items"]["j"]["last_done"]["reading"] == _TRUE
    assert state["items"]["new"]["start"]["reading"] == _TRUE
    # The user gave the last date, so the start is a real service. It stays.
    assert state["items"]["given"]["start"]["reading"] == _WRONG


def test_a_filled_reading_goes_with_the_only_reading() -> None:
    state = _odometer_state(None)
    _log(state, "s", 9, reading=_WRONG)
    _log(state, "filled", 10)
    document.delete_service(state, "s")
    service = state["services"]["filled"]
    assert service["reading"] is None and "reading_filled" not in service


def test_an_edit_before_this_rule_left_a_wrong_reading() -> None:
    """The reading of an edited service stayed in the earlier versions."""
    for change in ({"reading": 41700.0}, None):
        state = _odometer_state()
        _log(state, "s", 9, reading=_WRONG)
        _log(state, "other", 9, reading=100.0)
        state["services"]["s"]["reading"] = _TRUE
        if change:
            document.update_service(state, "s", change, today="2026-10-06")
        else:
            document.delete_service(state, "s")
        want = 41700 if change else 41000
        assert state["cars"]["c"]["odometer"]["value"] == want
        assert state["readings"]["c"][-1]["value"] == want
    # The reading of another service with the same time stays.
    state = _odometer_state()
    _log(state, "low", 9, reading=100.0)
    _log(state, "s", 9, reading=_TRUE)
    document.delete_service(state, "low")
    assert state["cars"]["c"]["odometer"]["value"] == _TRUE


@pytest.mark.parametrize(
    ("updated", "logged", "reading", "want"),
    [
        ("2026-10-04T09:00:00+02:00", "2025-01-01T09:00:00+02:00", 1100.0, 50000),
        ("2026-10-04T09:00:00+02:00", "2026-10-05T09:00:00+02:00", 1100.0, 50000),
        ("2026-10-04T09:00:00+02:00", "2025-01-01T09:00:00+02:00", 60000.0, 50000),
        ("2026-10-04T09:00:00+02:00", "2026-10-05T09:00:00+02:00", 60000.0, 60000),
        (None, "2026-10-05T09:00:00+02:00", 60000.0, 60000),
        (None, "2026-10-05T09:00:00+02:00", 1100.0, 50000),
    ],
)
def test_an_odometer_with_no_reading_stays(updated, logged, reading, want) -> None:
    """An import can give an odometer and no readings."""
    state = _odometer_state()
    state["readings"]["c"] = []
    state["cars"]["c"]["odometer"].update(value=50000.0, updated=updated)
    _log(state, "s", 9, reading=1000.0)
    state["services"]["s"]["logged"] = logged
    document.update_service(state, "s", {"reading": reading}, today="2026-10-06")
    assert state["cars"]["c"]["odometer"]["value"] == want


def test_2_services_with_1_reading_keep_it() -> None:
    state = _odometer_state()
    _log(state, "a", 9, reading=_TRUE)
    _log(state, "b", 10, reading=_TRUE)
    document.delete_service(state, "a")
    assert state["cars"]["c"]["odometer"]["value"] == _TRUE
    document.delete_service(state, "b")
    assert state["cars"]["c"]["odometer"]["value"] == 41000


def test_a_higher_reading_of_a_service_moves_the_odometer() -> None:
    state = _odometer_state()
    _log(state, "s", 9, reading=4180.0)
    assert state["cars"]["c"]["odometer"]["value"] == 41000
    document.update_service(state, "s", {"reading": _TRUE}, today="2026-10-06")
    assert state["cars"]["c"]["odometer"]["value"] == _TRUE
    # A lower reading is history, and a later typed reading stays the last one.
    document.update_service(state, "s", {"reading": 30000.0}, today="2026-10-06")
    assert state["cars"]["c"]["odometer"]["value"] == 41000
    outcome = readings.typed(
        state["cars"]["c"]["odometer"], 41500.0, "2026-10-05T12:00:00+02:00"
    )
    document.write_reading(state, "c", outcome, origin=None)
    fired = document.update_service(state, "s", {"reading": _TRUE}, today="2026-10-06")
    assert _names(fired) == ["service_updated"]
    assert state["cars"]["c"]["odometer"]["value"] == 41500


def test_an_undo_in_home_keeper_takes_the_reading_away() -> None:
    state = _odometer_state()
    done = {"task_id": "t", "completed_at": "2026-10-05T09:00:00+02:00"}
    common = {"tz": TZ, "today": "2026-10-05"}
    now = done["completed_at"]
    data = {**done, "reading": _WRONG}
    document.log_completion(state, "i", data, service_id="s", now=now, **common)
    assert state["cars"]["c"]["odometer"]["value"] == _WRONG
    document.remove_completion(state, "t", now, today="2026-10-05")
    assert state["cars"]["c"]["odometer"]["value"] == 41000


def test_a_backup_of_a_wrong_service_keeps_1_reading() -> None:
    state = _odometer_state()
    _log(state, "s", 9, reading=_WRONG)
    backup = import_export.export_document(state, "1")
    document.update_service(state, "s", {"reading": _TRUE}, today="2026-10-06")
    plan = import_export.plan_import(
        state, backup, entity_ids=set(), today="2026-10-06"
    )
    document.import_plan(state, plan)
    assert state["services"]["s"]["reading"] == _WRONG
    assert [r["value"] for r in state["readings"]["c"]] == [41000, _WRONG]
    assert state["cars"]["c"]["odometer"]["value"] == _WRONG


def test_a_backup_brings_back_a_service_that_hides_another() -> None:
    """The delete showed the lower reading. The import hides it again."""
    state = _odometer_state()
    _log(state, "s", 9, reading=41800.0)
    _log(state, "low", 10, reading=41500.0)
    _log(state, "filled", 11)
    backup = import_export.export_document(state, "1")
    document.delete_service(state, "s")
    assert state["cars"]["c"]["odometer"]["value"] == 41500
    plan = import_export.plan_import(
        state, backup, entity_ids=set(), today="2026-10-06"
    )
    fired = document.import_plan(state, plan)
    assert _names(fired) == ["data_imported"]
    assert state["cars"]["c"]["odometer"]["value"] == 41800
    assert state["services"]["filled"]["reading"] == 41800
    assert state["readings"]["c"] == backup["data"]["readings"]["c"]
