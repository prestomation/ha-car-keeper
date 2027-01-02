"""A model test of the import over a document that changes.

A Hypothesis state machine changes a document with 1 car: readings, corrections,
services and a change of the unit. It also exports the document, and later imports 1 of
these exports, as an admin does with an old file. ``fork`` goes back to an old export,
as a second installation does, so an import can also be newer than the document. After
each step it checks the invariants:

* The odometer is the newest reading, in the unit of the car.
* An import never takes the odometer back to an older reading.
* The readings are in time order, with at most 1 sensor reading a day.
* A load repairs nothing, and each read accepts the document.
* A second import of the same file changes nothing.
"""

from __future__ import annotations

import copy
import datetime as dt

import ex.history as h
import ex.import_export as ie
import ex.models as m
import ex.projections as pr
import ex.readings as r
import ex.records as rec
import ex.units as u
from ex.models import CarKeeperError
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, initialize, invariant, rule
from stateful import STATEFUL

START = dt.datetime(2026, 1, 1, 8, tzinfo=dt.UTC)
TODAY = "2027-01-01"
VALUES = st.integers(0, 300_000).map(float)
HOURS = st.integers(1, 48)
UNITS = st.sampled_from(["km", "mi"])


class ImportMachine(RuleBasedStateMachine):
    """1 car, its exports, and the imports of them."""

    @initialize(value=st.one_of(st.none(), VALUES), unit=UNITS)
    def start(self, value: float | None, unit: str) -> None:
        self.clock = START
        self.services = 0
        self.state = m.empty_state()
        car = m.build_car(
            {"name": "Civic", "unit": unit},
            car_id="c",
            today="2026-01-01",
            default_unit="km",
        )
        self.state["cars"]["c"] = car
        self.state["readings"]["c"] = []
        self.state["items"]["i"] = m.build_item(
            {"name": "Oil", "interval_distance": 10000},
            item_id="i",
            car=car,
            today="2026-01-01",
        )
        if value is not None:
            self._store(r.typed(car["odometer"], value, self._now(1)))
        # Each export, with the time of the last reading in it.
        self.exports = [ie.export_document(self.state, "x")]

    @property
    def car(self) -> dict:
        return self.state["cars"]["c"]

    def _now(self, hours: int) -> str:
        self.clock += dt.timedelta(hours=hours)
        return self.clock.isoformat()

    def _store(self, outcome: r.Outcome) -> None:
        self.car["odometer"] = outcome.odometer
        if outcome.reading is not None:
            self.state["readings"]["c"] = r.add(
                self.state["readings"]["c"], outcome.reading
            )

    @rule(value=VALUES, hours=HOURS)
    def typed(self, value: float, hours: int) -> None:
        try:
            self._store(r.typed(self.car["odometer"], value, self._now(hours)))
        except CarKeeperError as err:
            assert err.key == "odometer_decreased"

    @rule(value=VALUES, hours=HOURS)
    def sensor(self, value: float, hours: int) -> None:
        odometer, now = self.car["odometer"], self._now(hours)
        self._store(r.from_entity(odometer, value, "km", self.car["unit"], now))

    @rule(value=VALUES, hours=HOURS)
    def correct(self, value: float, hours: int) -> None:
        self._store(r.corrected(self.car["odometer"], value, self._now(hours)))

    @rule(unit=UNITS)
    def change_unit(self, unit: str) -> None:
        """The same steps as ``CarStore.update_car`` with a new unit."""
        old = self.car["unit"]
        if unit == old:
            return
        self.car["unit"] = unit
        self.car["odometer"] = r.convert_odometer(self.car["odometer"], old, unit)
        rows = self.state["readings"]["c"]
        self.state["readings"]["c"] = r.convert_readings(rows, old, unit)
        item = self.state["items"]["i"]
        item["interval_distance"] = u.round_interval(
            u.convert(item["interval_distance"], old, unit)
        )

    @rule(hours=HOURS)
    def log(self, hours: int) -> None:
        now = self._now(hours)
        self.services += 1
        service = m.build_service(
            {"date": now[:10], "reading": self.car["odometer"]["value"]}
            | {"items": ["i"]},
            service_id=f"s{self.services}",
            car=self.car,
            items=self.state["items"],
            today=now[:10],
            now=now,
        )
        self.state["services"][service["id"]] = service
        self.state["items"].update(
            h.refresh(self.state["items"], self.state["services"], ["i"])
        )

    @rule()
    def export(self) -> None:
        self.exports.append(ie.export_document(self.state, "x"))

    def _import(self, state: dict, document: dict) -> tuple[dict, dict]:
        plan = ie.plan_import(state, document, entity_ids=set(), today=TODAY)
        assert plan["report"]["ok"], plan["report"]["problems"]
        return ie.apply_plan(state, plan), plan["report"]["counts"]

    @rule(pick=st.randoms(use_true_random=False))
    def import_old(self, pick) -> None:
        document = copy.deepcopy(pick.choice(self.exports))
        before = copy.deepcopy(self.state)
        self.state, _ = self._import(before, document)
        old, new = before["cars"]["c"]["odometer"], self.car["odometer"]
        given = document["data"]["cars"][0]["odometer"]
        if old["updated"] and (given["updated"] or "") <= old["updated"]:
            assert (new["value"], new["updated"]) == (old["value"], old["updated"])
        else:
            assert new["updated"] == given["updated"]
        assert self.car["unit"] == before["cars"]["c"]["unit"]
        again, counts = self._import(self.state, document)
        assert again == self.state
        assert all(c["created"] == c["updated"] == 0 for c in counts.values())

    @rule(pick=st.randoms(use_true_random=False))
    def fork(self, pick) -> None:
        """Keep an export of this installation, and go on from an old export."""
        document = copy.deepcopy(pick.choice(self.exports))
        self.export()
        self.state, _ = self._import(m.empty_state(), document)

    @invariant()
    def the_odometer_is_the_newest_reading(self) -> None:
        rows, odometer = self.state["readings"]["c"], self.car["odometer"]
        assert bool(rows) == (odometer["value"] is not None)
        if rows:
            assert odometer["value"] == rows[-1]["value"]
            assert odometer["updated"] == rows[-1]["ts"]

    @invariant()
    def the_readings_are_in_order(self) -> None:
        rows = self.state["readings"]["c"]
        stamps = [row["ts"] for row in rows]
        assert stamps == sorted(set(stamps))
        days = [row["ts"][:10] for row in rows if row["source"] == "entity"]
        assert len(days) == len(set(days))

    @invariant()
    def each_read_accepts_the_document(self) -> None:
        assert rec.repair(self.state, TODAY) == (self.state, [])
        pr.project_state(self.state, today=TODAY, tab=True, revision=1)


TestImport = ImportMachine.TestCase
TestImport.settings = STATEFUL
