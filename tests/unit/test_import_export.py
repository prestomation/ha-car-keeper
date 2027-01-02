"""Import and export: the round trip and the fixed points.

* An export of a document, imported into an empty document, gives the same
  records, apart from the fields in ``NOT_EXPORTED``.
* An import of an export into the same document changes nothing.
* An export of an import of an export is the first export.
"""

from __future__ import annotations

import copy
from zoneinfo import ZoneInfo

import ex.document as document
import ex.history as h
import ex.import_export as ie
import ex.models as m
import ex.projections as pr
import ex.records as rec
import ex.task_plan as tp
import ex.units as u
import pytest
from hypothesis import given
from hypothesis import strategies as st

VERSION = "0.1.0b2"
TODAY = "2026-06-01"
NAMES = (
    st.text(alphabet="abcdefghij ", min_size=1, max_size=8).map(str.strip).filter(bool)
)


#: The first and the last date that a document can hold, and days near them.
DATES = st.sampled_from(["2026-01-01", "2026-02-15", "2999-12-31", "1900-01-01"])


@st.composite
def documents(draw) -> dict:
    state = m.empty_state()
    for c in range(draw(st.integers(0, 3))):
        car = m.build_car(
            {
                "name": f"{draw(NAMES)} {c}",
                "vin": draw(st.sampled_from(["", f"VIN{c}"])),
                "unit": draw(st.sampled_from(["km", "mi"])),
                "odometer": draw(st.one_of(st.none(), st.integers(0, 90000))),
                "fuel": draw(st.sampled_from(m.FUELS)),
            },
            car_id=f"c{c}",
            today="2026-01-01",
            default_unit="km",
        )
        if draw(st.booleans()):
            car["odometer"] = {
                **car["odometer"],
                "source": "entity",
                "entity_id": "sensor.odo",
            }
        state["cars"][car["id"]] = car
        # The value of the odometer is the last reading, as the store keeps it.
        value = car["odometer"]["value"]
        count = 0 if value is None else draw(st.integers(1, 3))
        rows = [
            {
                "ts": f"2026-0{i + 1}-01T00:00:00+00:00",
                "value": u.round_reading(value * (i + 1) / count),
                "source": "manual",
                "by": None,
            }
            for i in range(count)
        ]
        state["readings"][car["id"]] = rows
        if rows:
            car["odometer"]["updated"] = rows[-1]["ts"]
        for i in range(draw(st.integers(0, 3))):
            item = m.build_item(
                {
                    "name": f"job {i}",
                    "kind": draw(st.sampled_from(m.ITEM_KINDS)),
                    "interval_distance": draw(
                        st.one_of(st.none(), st.integers(1000, 20000))
                    ),
                    "interval_months": draw(st.integers(1, 24)),
                    "due_date": draw(DATES),
                    "last_date": draw(DATES),
                },
                item_id=f"c{c}i{i}",
                car=car,
                today="2026-01-01",
            )
            state["items"][item["id"]] = item
        items = [i for i in state["items"] if i.startswith(f"c{c}i")]
        for s in range(draw(st.integers(0, 3))):
            service = m.build_service(
                {
                    "date": draw(DATES),
                    "reading": draw(st.one_of(st.none(), st.integers(0, 90000))),
                    "items": draw(st.lists(st.sampled_from(items), unique=True))
                    if items
                    else [],
                    "cost": draw(st.one_of(st.none(), st.integers(0, 500))),
                },
                service_id=f"c{c}s{s}",
                car=car,
                items=state["items"],
                today="2026-01-01",
                now=f"2026-01-01T00:00:0{s}+00:00",
            )
            state["services"][service["id"]] = service
    state["items"].update(
        h.refresh(
            state["items"], state["services"], list(state["items"]), state["readings"]
        )
    )
    state["settings"]["templates"] = draw(
        st.sampled_from([{}, {"engine_oil": {"km": 9000}}])
    )
    return state


def _without_bookkeeping(state: dict) -> dict:
    out = copy.deepcopy(state)
    for section, keys in ie.NOT_EXPORTED.items():
        for record in out[section].values():
            for key in keys:
                record.pop(key, None)
    return out


@given(documents())
def test_round_trip_into_an_empty_document(state: dict) -> None:
    exported = ie.export_document(state, VERSION)
    plan = ie.plan_import(
        m.empty_state(), exported, entity_ids={"sensor.odo"}, today=TODAY
    )
    assert plan["report"]["ok"], plan["report"]["problems"]
    imported = ie.apply_plan(m.empty_state(), plan)
    assert _without_bookkeeping(imported) == _without_bookkeeping(state)
    # last_done follows from the imported history.
    for item_id, item in imported["items"].items():
        assert item["last_done"] == state["items"][item_id]["last_done"]


@given(documents())
def test_import_of_an_export_into_the_same_document_is_a_fixed_point(
    state: dict,
) -> None:
    exported = ie.export_document(state, VERSION)
    plan = ie.plan_import(state, exported, entity_ids={"sensor.odo"}, today=TODAY)
    counts = plan["report"]["counts"]
    for section in ("cars", "items", "services", "readings"):
        assert counts[section]["created"] == 0 and counts[section]["updated"] == 0, (
            section
        )
    assert ie.apply_plan(state, plan) == state


@given(documents())
def test_export_import_export_is_the_identity(state: dict) -> None:
    first = ie.export_document(state, VERSION)
    imported = ie.apply_plan(
        m.empty_state(),
        ie.plan_import(m.empty_state(), first, entity_ids={"sensor.odo"}, today=TODAY),
    )
    assert ie.export_document(imported, VERSION) == first


def test_a_missing_sensor_becomes_a_typed_odometer() -> None:
    state = m.empty_state()
    car = m.build_car({"name": "A"}, car_id="c", today="2026-01-01", default_unit="km")
    car["odometer"] = {
        **car["odometer"],
        "source": "entity",
        "entity_id": "sensor.gone",
    }
    state["cars"]["c"] = car
    plan = ie.plan_import(
        m.empty_state(),
        ie.export_document(state, VERSION),
        entity_ids=set(),
        today=TODAY,
    )
    assert plan["report"]["ok"]
    assert plan["report"]["problems"] == [
        {
            "level": "warning",
            "path": "cars[0].odometer.entity_id",
            "key": "import_entity_missing",
            "params": {"entity_id": "sensor.gone"},
        }
    ]
    assert plan["writes"]["cars"]["c"]["odometer"]["source"] == "manual"


def test_matches_a_car_by_vin_then_by_name() -> None:
    state = m.empty_state()
    for car_id, name, vin in (("x", "Civic", "VIN1"), ("y", "Golf", "")):
        state["cars"][car_id] = m.build_car(
            {"name": name, "vin": vin},
            car_id=car_id,
            today="2026-01-01",
            default_unit="km",
        )
    other = m.empty_state()
    other["cars"]["a"] = m.build_car(
        {"name": "Renamed", "vin": "VIN1"},
        car_id="a",
        today="2026-01-01",
        default_unit="km",
    )
    other["cars"]["b"] = m.build_car(
        {"name": "golf"}, car_id="b", today="2026-01-01", default_unit="km"
    )
    other["items"]["j"] = m.build_item(
        {"name": "Oil", "interval_months": 12},
        item_id="j",
        car=other["cars"]["b"],
        today="2026-01-01",
    )
    plan = ie.plan_import(
        state, ie.export_document(other, VERSION), entity_ids=set(), today=TODAY
    )
    assert set(plan["writes"]["cars"]) == {"x", "y"}
    assert plan["writes"]["cars"]["x"]["name"] == "Renamed"
    assert plan["writes"]["items"]["j"]["car_id"] == "y"
    assert plan["report"]["counts"]["cars"] == {
        "created": 0,
        "updated": 2,
        "unchanged": 0,
    }


def test_errors_block_the_import() -> None:
    def problems(document, state=None):
        plan = ie.plan_import(
            state or m.empty_state(), document, entity_ids=set(), today=TODAY
        )
        assert plan["writes"] == {} and not plan["report"]["ok"]
        return [(p["level"], p["path"], p["key"]) for p in plan["report"]["problems"]]

    assert problems([]) == [("error", "", "import_not_a_document")]
    assert problems({"format": 2, "data": {}}) == [
        ("error", "format", "import_format_too_new")
    ]
    assert problems({"format": "1", "data": {}}) == [
        ("error", "format", "import_format_too_new")
    ]
    bad_car = {
        "format": 1,
        "data": {"cars": [{"id": "", "name": " ", "unit": "ly"}, 5]},
    }
    assert problems(bad_car) == [
        ("error", "cars[0].id", "import_missing_field"),
        ("error", "cars[0].name", "import_missing_field"),
        ("error", "cars[0].odometer", "import_missing_field"),
        ("error", "cars[0].unit", "import_bad_value"),
        ("error", "cars[1]", "import_not_a_record"),
    ]
    orphans = {
        "format": 1,
        "data": {
            "items": [{"id": "i", "car_id": "nope", "name": "x"}, "x"],
            "services": [{"id": "s", "car_id": "nope"}, {"x": 1}],
            "readings": {"nope": []},
        },
    }
    assert problems(orphans) == [
        ("error", "items[0].car_id", "import_unknown_car"),
        ("error", "items[1]", "import_not_a_record"),
        ("error", "services[0].car_id", "import_unknown_car"),
        ("error", "services[1].id", "import_missing_field"),
        ("error", "services[1].car_id", "import_unknown_car"),
        ("error", "readings.nope", "import_unknown_car"),
    ]
    state = m.empty_state()
    state["cars"]["c"] = m.build_car(
        {"name": "A"}, car_id="c", today="2026-01-01", default_unit="km"
    )
    unknown_item = {
        "format": 1,
        "data": {
            "services": [
                {"id": "s", "car_id": "c", "date": "2026-01-02", "items": ["zz"]}
            ]
        },
    }
    assert problems(unknown_item, state) == [
        ("error", "services[0].items", "import_unknown_item")
    ]


def test_settings_and_new_readings_merge() -> None:
    state = m.empty_state()
    state["cars"]["c"] = m.build_car(
        {"name": "A"}, car_id="c", today="2026-01-01", default_unit="km"
    )
    state["readings"]["c"] = [
        {"ts": "2026-01-01", "value": 1.0, "source": "manual", "by": None}
    ]
    document = {
        "format": 1,
        "version": "x",
        "data": {
            "readings": {
                "c": [
                    {"ts": "2026-01-01", "value": 1.0, "source": "manual", "by": None},
                    {"ts": "2025-12-01", "value": 0.5, "source": "manual", "by": None},
                ]
            },
            "settings": {"unit": "mi"},
        },
    }
    plan = ie.plan_import(state, document, entity_ids=set(), today=TODAY)
    assert plan["report"]["counts"]["readings"] == {
        "created": 1,
        "updated": 0,
        "unchanged": 1,
    }
    out = ie.apply_plan(state, plan)
    assert [r["ts"] for r in out["readings"]["c"]] == ["2025-12-01", "2026-01-01"]
    assert out["settings"] == {"unit": "mi", "templates": {}}


def test_export_shape() -> None:
    exported = ie.export_document(m.empty_state(), VERSION)
    assert exported == {
        "format": 1,
        "version": VERSION,
        "data": {
            "cars": [],
            "items": [],
            "services": [],
            "readings": {},
            "settings": {"unit": "km", "templates": {}},
        },
        "skipped": {},
    }
    for section, keys in ie.NOT_EXPORTED.items():
        assert not set(keys) & set(ie.FIELDS[section]), section
        assert all(reason for reason in keys.values())


# ── An import over a car that is there ───────────────────────────────────────


def _garage(unit: str = "km") -> dict:
    """1 car with each field filled, 1 job, 1 service record and 1 reading."""
    state = m.empty_state()
    car = m.build_car(
        {
            "name": "Civic",
            "vin": "VIN1",
            "plate": "ABC-123",
            "unit": unit,
            "odometer": 20000,
            "lead_distance": 800,
            "lead_days": 20,
            "notes": "keep me",
        },
        car_id="c",
        today="2026-01-01",
        default_unit="km",
    )
    state["cars"]["c"] = {**car, "hk_asset_id": "asset", "photo": {"file": "x"}}
    state["items"]["i"] = m.build_item(
        {"name": "Oil", "interval_distance": 15000, "interval_months": 12},
        item_id="i",
        car=car,
        today="2026-01-01",
    )
    state["services"]["s"] = m.build_service(
        {"date": "2026-02-01", "reading": 19000, "items": ["i"], "shop": "Shop"},
        service_id="s",
        car=car,
        items=state["items"],
        today="2026-02-01",
        now="2026-02-01T10:00:00+00:00",
    )
    state["readings"]["c"] = [
        {"ts": "2026-01-01", "value": 20000.0, "source": "manual", "by": None}
    ]
    state["items"].update(
        h.refresh(state["items"], state["services"], ["i"], state["readings"])
    )
    return state


def _import(state: dict, **data) -> tuple[dict, dict]:
    plan = ie.plan_import(
        state, {"format": 1, "data": data}, entity_ids=set(), today=TODAY
    )
    out = copy.deepcopy(state)
    document.import_plan(out, plan)
    return out, plan["report"]


def _paths(report: dict) -> list[tuple[str, str]]:
    return [(p["path"], p["key"]) for p in report["problems"]]


def test_a_key_that_the_document_does_not_have_stays() -> None:
    state = _garage()
    out, report = _import(
        state,
        cars=[{"id": "c", "make": "Honda"}],
        items=[{"id": "i", "notes": "5W-30"}],
        services=[{"id": "s", "cost": 90}],
    )
    assert report["ok"], report["problems"]
    assert out["cars"]["c"] == {**state["cars"]["c"], "make": "Honda"}
    assert out["items"]["i"] == {**state["items"]["i"], "notes": "5W-30"}
    assert out["services"]["s"] == {**state["services"]["s"], "cost": 90.0}


def test_a_null_clears_only_a_field_that_can_be_empty() -> None:
    state = _garage()
    out, report = _import(
        state,
        cars=[{"id": "c", "year": None, "vin": None, "lead_days": None}],
        items=[{"id": "i", "interval_months": None, "name": None}],
    )
    assert report["ok"], report["problems"]
    assert out["cars"]["c"] == state["cars"]["c"]
    assert out["items"]["i"] == {**state["items"]["i"], "interval_months": None}


def test_a_part_of_the_odometer_keeps_the_other_part() -> None:
    state = _garage()
    out, _ = _import(state, cars=[{"id": "c", "odometer": {"value": 21000}}])
    old = state["cars"]["c"]["odometer"]
    assert out["cars"]["c"]["odometer"] == {**old, "value": 21000.0}


def test_an_import_in_another_unit_is_converted() -> None:
    """The car keeps its unit. Each distance of the document gets that unit."""
    state = _garage("km")
    out, report = _import(
        state,
        cars=[
            {
                "id": "x",
                "vin": "vin1",
                "unit": "mi",
                "lead_distance": 1000,
                "odometer": {"source": "manual", "value": 15000, "offset": 100},
            }
        ],
        items=[
            {
                "id": "new",
                "car_id": "x",
                "name": "Tires",
                "interval_distance": 10000,
                "lead_distance": 500,
                "start": {"date": "2026-01-01", "reading": 10000},
            }
        ],
        services=[
            {"id": "t", "car_id": "x", "date": "2026-03-01", "reading": 12000},
        ],
        readings={"x": [{"ts": "2026-03-01", "value": 15000, "source": "manual"}]},
    )
    assert report["ok"], report["problems"]
    car = out["cars"]["c"]
    assert set(out["cars"]) == {"c"} and car["unit"] == "km"
    assert car["lead_distance"] == 1609
    assert car["odometer"]["value"] == 24140.2
    assert car["odometer"]["offset"] == 160.9
    item = out["items"]["new"]
    assert item["car_id"] == "c"
    assert item["interval_distance"] == 16093 and item["lead_distance"] == 805
    assert item["start"] == {"date": "2026-01-01", "reading": 16093.4}
    assert out["services"]["t"]["reading"] == 19312.1
    assert [r["value"] for r in out["readings"]["c"]] == [20000.0, 24140.2]


def test_a_second_import_changes_nothing() -> None:
    other = ie.export_document(_garage("mi"), VERSION)["data"]
    other["cars"][0]["id"] = other["items"][0]["car_id"] = "x"
    other["services"][0]["car_id"] = "x"
    other["readings"] = {"x": other["readings"]["c"]}
    once, report = _import(_garage("km"), **other)
    assert report["ok"], report["problems"]
    twice, report = _import(once, **other)
    assert twice == once
    for section in ("cars", "items", "services", "readings"):
        assert report["counts"][section]["created"] == 0, section
        assert report["counts"][section]["updated"] == 0, section


def test_an_export_of_the_first_beta_imports() -> None:
    """0.1.0b1 had British ids. The load migrates them, and so does the import."""
    car = {"id": "a", "name": "A", "unit": "km", "fuel": "petrol"}
    out, report = _import(
        m.empty_state(),
        cars=[{**car, "odometer": {"source": "manual", "value": 1}}],
        items=[
            {
                "id": "i",
                "car_id": "a",
                "name": "T",
                "interval_months": 1,
                "template_id": "tyre_check",
            }
        ],
        settings={"templates": {"gearbox_oil": {"months": 6}}, "other": 1},
    )
    assert report["ok"], report["problems"]
    assert out["cars"]["a"]["fuel"] == "gasoline"
    assert out["items"]["i"]["template_id"] == "tire_check"
    assert out["settings"] == {
        "unit": "km",
        "templates": {"transmission_oil": {"months": 6}},
    }


# ── Records that are not valid ───────────────────────────────────────────────


def test_each_field_with_an_error_is_reported() -> None:
    """These records came in with ``ok`` before, and then stopped each read."""
    state = _garage()
    out, report = _import(
        state,
        cars=[
            {"id": "c", "year": "new", "fuel": "steam", "odometer": "many"},
            {"id": "d", "name": "D", "unit": "km", "odometer": {"value": "x"}},
        ],
        items=[{"id": "j", "car_id": "d", "name": "1 error for 1 car"}],
        services=[{"id": "t", "car_id": "d", "date": "2026-01-01"}],
        readings={"d": []},
        settings={"unit": "ly", "templates": {"nope": {}}},
    )
    assert not report["ok"] and out == state
    assert _paths(report) == [
        ("cars[0].year", "invalid_field"),
        ("cars[0].fuel", "invalid_field"),
        ("cars[0].odometer", "invalid_field"),
        ("cars[1].odometer.value", "invalid_field"),
        ("settings.unit", "import_bad_value"),
        ("settings.templates", "template_not_found"),
    ]
    out, report = _import(
        state,
        items=[{"id": "i", "interval_distance": "far"}],
        services=[
            {"id": "s", "car_id": "c", "date": "soon", "reading": -1},
            {"id": "t", "car_id": "c", "date": "2026-01-01", "items": "i"},
            {"id": "u", "car_id": "c"},
        ],
        readings={"c": [7, {"ts": "2026-01-01", "value": "x"}, {"value": 2}]},
    )
    assert not report["ok"] and out == state
    assert _paths(report) == [
        ("items[0].interval_distance", "invalid_field"),
        ("services[0].reading", "out_of_range"),
        ("services[0].date", "invalid_date"),
        ("services[1].items", "invalid_field"),
        ("services[2].date", "import_missing_field"),
        ("readings.c[0]", "import_not_a_record"),
        ("readings.c[1].value", "invalid_field"),
        ("readings.c[2].ts", "import_missing_field"),
    ]


def test_a_section_of_the_wrong_type_is_reported() -> None:
    state = _garage()
    out, report = _import(
        state, cars={}, items="x", services=3, readings=[], settings=[]
    )
    assert out == state
    assert _paths(report) == [
        (name, "import_bad_value")
        for name in ("cars", "items", "services", "readings", "settings")
    ]
    _, report = _import(state, readings={"c": "x"})
    assert _paths(report) == [("readings.c", "import_bad_value")]


def test_a_record_of_another_car_is_refused() -> None:
    state = _garage()
    new = {"id": "d", "name": "D", "unit": "km", "odometer": {"value": 1}}
    _, report = _import(
        state,
        cars=[new],
        items=[{"id": "i", "car_id": "d"}],
        services=[{"id": "s", "car_id": "d"}],
    )
    assert _paths(report) == [
        ("items[0].car_id", "import_bad_value"),
        ("services[0].car_id", "import_bad_value"),
    ]


def test_a_job_with_no_limit_comes_in_with_a_warning() -> None:
    """A load keeps such a job, so an export of Car Keeper can have it."""
    date = {"id": "k", "car_id": "c", "name": "Date", "kind": "date"}
    job = {"id": "j", "car_id": "c", "name": "No limit"}
    out, report = _import(_garage(), items=[job, date])
    assert report["ok"]
    assert [(p["level"], p["path"], p["key"]) for p in report["problems"]] == [
        ("warning", "items[0].interval_months", "interval_required"),
        ("warning", "items[1].due_date", "field_required"),
    ]
    assert report["problems"][1]["params"] == {"field": "due_date"}
    assert out["items"]["j"]["interval_months"] is None
    # It goes out and comes in again, here and in an empty home.
    for home in (out, m.empty_state()):
        again, report = _import(home, **ie.export_document(out, "x")["data"])
        assert report["ok"] and "j" in again["items"] and "k" in again["items"]
    # Each other error still stops the import.
    for bad, field in (
        ({**date, "name": " "}, "name"),
        ({**job, "notes": 3, "parts": 3}, "parts"),
    ):
        _, report = _import(_garage(), items=[bad])
        assert not report["ok"]
        assert f"items[0].{field}" in [p["path"] for p in report["problems"]]


def test_an_import_keeps_the_starter_jobs_that_it_does_not_have() -> None:
    state = _garage()
    state["settings"]["templates"] = {
        "engine_oil": {"km": 9000, "enabled": False},
        "wipers": {"months": 6},
        "coolant": {"km": None},
    }
    given = {"engine_oil": {"months": 6}, "adblue": {"km": 5000}, "wipers": None}
    out, report = _import(state, settings={"templates": given})
    assert report["ok"]
    assert out["settings"]["templates"] == {
        "engine_oil": {"km": 9000, "enabled": False, "months": 6},
        "wipers": {"months": 6},
        "coolant": {"km": None},
        "adblue": {"km": 5000},
    }
    # The 2 together leave no interval, so the intervals of the file win.
    state["settings"]["templates"]["coolant"]["enabled"] = False
    out, report = _import(state, settings={"templates": {"coolant": {"months": None}}})
    assert report["ok"]
    coolant = out["settings"]["templates"]["coolant"]
    assert coolant == {"months": None, "enabled": False}


def test_an_import_reads_a_starter_job_with_no_interval_as_a_load_does() -> None:
    state = _garage()
    none = {"km": None, "months": None}
    given = {"engine_oil": {**none, "enabled": False}, "wipers": none}
    for stored, want in (
        ({}, {"engine_oil": {"enabled": False}}),
        (
            {"engine_oil": {"km": 9000}, "wipers": {"months": 6}},
            {"engine_oil": {"km": 9000, "enabled": False}, "wipers": {"months": 6}},
        ),
    ):
        state["settings"]["templates"] = stored
        out, report = _import(state, settings={"templates": given})
        assert report["ok"] and out["settings"]["templates"] == want
    _, report = _import(state, settings={"templates": [1]})
    assert _paths(report) == [("settings.templates", "invalid_field")]


JUNK = st.recursive(
    st.one_of(
        st.none(),
        st.booleans(),
        st.integers(-5, 10**9),
        st.floats(),
        st.sampled_from(
            ["", "x", "km", "mi", "c", "i", "2026-01-01", "date", "s" * 999]
        ),
    ),
    lambda inner: st.one_of(
        st.lists(inner, max_size=2),
        st.dictionaries(
            st.sampled_from(["id", "name", "value", "ts"]), inner, max_size=3
        ),
    ),
    max_leaves=4,
)


@st.composite
def damaged(draw) -> dict:
    """A document in which some fields have a value of any type."""
    state = draw(documents())
    for section, fields in ie.FIELDS.items():
        for record in state[section].values():
            for key in draw(st.lists(st.sampled_from(fields[1:]), max_size=2)):
                record[key] = draw(JUNK)
    for rows in state["readings"].values():
        rows.extend(draw(st.lists(JUNK, max_size=2)))
    return state


@given(damaged())
def test_an_import_never_stores_a_record_that_a_load_repairs(state: dict) -> None:
    """Each document gives a report. What the import writes is correct."""
    plan = ie.plan_import(
        m.empty_state(),
        {
            "format": 1,
            "data": {k: list(v.values()) for k, v in state.items() if k in ie.FIELDS}
            | {"readings": state["readings"]},
        },
        entity_ids={"sensor.odo"},
        today=TODAY,
    )
    out = ie.apply_plan(m.empty_state(), plan)
    assert plan["report"]["ok"] or out == m.empty_state()
    assert rec.repair(out, TODAY) == (out, [])


# ── The load of a damaged file ───────────────────────────────────────────────


@given(documents())
def test_a_correct_document_has_no_repair(state: dict) -> None:
    assert rec.repair(state, TODAY) == (state, [])


@given(damaged())
def test_each_damaged_document_is_readable_after_the_repair(state: dict) -> None:
    fixed, changed = rec.repair(state, TODAY)
    assert set(fixed["cars"]) == set(state["cars"])
    for car_id in fixed["cars"]:
        pr.project_car(fixed, car_id, TODAY)
    # The repair is stable: a second load changes nothing.
    assert rec.repair(fixed, TODAY) == (fixed, [])
    # ``last_done`` is a computed value. A new one is no repair.
    for item in [*fixed["items"].values(), *state["items"].values()]:
        if isinstance(item, dict):
            item.pop("last_done", None)
    assert bool(changed) or fixed == state


def test_the_repair_keeps_the_good_fields() -> None:
    state = _garage()
    state["cars"]["c"].update(year="new", fuel="steam", name=None, notes="n" * 20000)
    state["cars"]["c"]["odometer"]["offset"] = "x"
    state["items"]["i"]["interval_distance"] = "far"
    state["items"]["gone"] = {**state["items"]["i"], "car_id": "zz"}
    state["items"]["text"] = "x"
    state["services"]["s"]["items"] = ["i", "gone"]
    state["services"]["lost"] = {"car_id": "zz"}
    state["cars"]["list"] = []
    state["readings"]["c"].append({"ts": "2026-01-01"})
    state["readings"]["zz"] = []
    state["settings"]["templates"] = {"wipers": {"months": 6}, "nope": {}}
    fixed, changed = rec.repair(state, TODAY)
    car = fixed["cars"]["c"]
    assert (car["year"], car["fuel"], car["name"]) == (None, "other", "?")
    assert car["notes"] == "n" * len(car["notes"]) and 0 < len(car["notes"]) < 20000
    assert (car["vin"], car["plate"]) == ("VIN1", "ABC-123")
    assert car["hk_asset_id"] == "asset"
    assert car["odometer"]["value"] == 20000.0 and car["odometer"]["offset"] == 0
    assert set(fixed["items"]) == {"i"}
    assert fixed["items"]["i"]["interval_distance"] is None
    assert fixed["items"]["i"]["interval_months"] == 12
    assert fixed["items"]["i"]["last_done"]["service_id"] == "s"
    assert set(fixed["services"]) == {"s"}
    assert fixed["services"]["s"]["items"] == ["i"]
    assert fixed["readings"] == {"c": state["readings"]["c"][:1]}
    assert fixed["settings"]["templates"] == {"wipers": {"months": 6}}
    assert changed == [
        "cars.c.fuel",
        "cars.c.name",
        "cars.c.notes",
        "cars.c.odometer",
        "cars.c.year",
        "cars.list",
        "items.i.interval_distance",
        "items.gone",
        "items.text",
        "services.s.items",
        "services.lost",
        "readings.c",
        "readings.zz",
        "settings.templates",
    ]


# ── An old export ────────────────────────────────────────────────────────────


def _reading(ts: str, value: float, source: str = "manual") -> dict:
    return {"ts": ts, "value": value, "source": source, "by": None}


def _timed(value: float, ts: str | None, rows: list[dict]) -> dict:
    state = _garage()
    state["cars"]["c"]["odometer"].update(value=value, updated=ts)
    state["readings"]["c"] = rows
    return state


OLD = _reading("2026-01-01T08:00:00+00:00", 10000.0)
NEW = _reading("2026-03-01T08:00:00+00:00", 12000.0)


def test_an_old_export_does_not_take_the_odometer_back() -> None:
    export = ie.export_document(_timed(10000.0, OLD["ts"], [OLD]), VERSION)
    state = _timed(12000.0, NEW["ts"], [OLD, NEW])
    state["cars"]["c"]["odometer"].update(source="entity", entity_id="sensor.odo")
    plan = ie.plan_import(state, export, entity_ids=set(), today=TODAY)
    assert plan["report"]["ok"] and plan["report"]["problems"] == []
    assert ie.apply_plan(state, plan) == state


def test_a_newer_export_moves_the_odometer_also_down() -> None:
    down = _reading("2026-04-01T08:00:00+00:00", 9000.0, "correction")
    newer = _timed(9000.0, down["ts"], [OLD, NEW, down])
    plan = ie.plan_import(
        _timed(12000.0, NEW["ts"], [OLD, NEW]),
        ie.export_document(newer, VERSION),
        entity_ids=set(),
        today=TODAY,
    )
    out = ie.apply_plan(newer, plan)
    assert out["cars"]["c"]["odometer"]["value"] == 9000.0
    assert out["readings"]["c"] == [OLD, NEW, down]


def test_a_newer_reading_with_no_odometer_moves_the_odometer() -> None:
    state = _timed(10000.0, OLD["ts"], [OLD])
    state["cars"]["c"]["odometer"]["lower"] = 9000.0
    out, report = _import(state, readings={"c": [NEW]})
    odometer = out["cars"]["c"]["odometer"]
    assert (odometer["value"], odometer["updated"]) == (12000.0, NEW["ts"])
    assert odometer["lower"] is None
    assert report["counts"]["cars"] == {"created": 0, "updated": 1, "unchanged": 0}
    # The same car in the document is counted 1 time.
    _, report = _import(state, cars=[{"id": "c"}], readings={"c": [NEW]})
    assert report["counts"]["cars"] == {"created": 0, "updated": 1, "unchanged": 0}
    # An older reading goes in the list, and the odometer stays.
    out, _ = _import(_timed(12000.0, NEW["ts"], [NEW]), readings={"c": [OLD]})
    assert out["cars"]["c"]["odometer"]["value"] == 12000.0
    assert out["readings"]["c"] == [OLD, NEW]


def test_a_value_with_no_time_only_moves_the_odometer_up() -> None:
    state = _timed(12000.0, NEW["ts"], [NEW])
    for value, want in ((11000, 12000.0), (None, 12000.0), (13000, 13000.0)):
        out, _ = _import(state, cars=[{"id": "c", "odometer": {"value": value}}])
        assert out["cars"]["c"]["odometer"]["value"] == want
    # A document with only the offset keeps the value and its time.
    out, _ = _import(
        state, cars=[{"id": "c", "odometer": {"offset": 5, "updated": OLD["ts"]}}]
    )
    old = state["cars"]["c"]["odometer"]
    assert out["cars"]["c"]["odometer"] == {**old, "offset": 5.0}


def test_an_export_in_km_into_the_same_car_in_miles_adds_nothing() -> None:
    state = _timed(10000.0, OLD["ts"], [OLD])
    state["items"]["i"]["interval_distance"] = 8047
    export = ie.export_document(state, VERSION)
    now = copy.deepcopy(state)
    now["cars"]["c"].update(unit="mi", lead_distance=497)
    now["cars"]["c"]["odometer"]["value"] = 6213.7
    now["readings"]["c"][0]["value"] = 6213.7
    now["items"]["i"]["interval_distance"] = 5000
    plan = ie.plan_import(now, export, entity_ids=set(), today=TODAY)
    out = ie.apply_plan(now, plan)
    assert [r["value"] for r in out["readings"]["c"]] == [6213.7]
    assert out["items"]["i"]["interval_distance"] == 5000
    assert out["cars"]["c"]["odometer"] == now["cars"]["c"]["odometer"]


def test_a_damaged_value_writes_nothing() -> None:
    for data, path in (
        ({"readings": {"c": [{"value": 5}]}}, "readings.c[0].ts"),
        ({"readings": {"c": [{**NEW, "value": "abc"}]}}, "readings.c[0].value"),
        (
            {"items": [{"id": "i", "interval_distance": "abc"}]},
            "items[0].interval_distance",
        ),
    ):
        state = _garage()
        out, report = _import(state, **data)
        assert [p for p, _ in _paths(report)] == [path]
        assert out == state


@given(documents(), damaged(), st.booleans())
def test_an_import_over_a_document_is_an_error_or_readable(
    state: dict, other: dict, old_ids: bool
) -> None:
    """A damaged or an old document gives an error and no write, or a good document."""
    document = ie.export_document(other, VERSION)
    if old_ids:
        for car in document["data"]["cars"]:
            car["fuel"] = "petrol"
        for item in document["data"]["items"]:
            item["template_id"] = "tyre_rotation"
    plan = ie.plan_import(state, document, entity_ids={"sensor.odo"}, today=TODAY)
    out = ie.apply_plan(state, plan)
    assert plan["report"]["ok"] or out == state
    assert rec.repair(out, TODAY) == (out, [])
    pr.project_state(out, today=TODAY, tab=True, revision=1)


def _linked() -> dict:
    state = _garage()
    state["services"]["s"]["hk_completions"] = {"i": {"task_id": "t", "ts": "x"}}
    state["services"]["s"]["reading_filled"] = True
    return state


def test_home_keeper_follows_an_import_that_changes_a_service() -> None:
    state = _linked()
    same, _ = _import(state, services=[{"id": "s", "car_id": "c", "shop": "Other"}])
    service = same["services"]["s"]
    assert service["hk_completions"] == {"i": {"task_id": "t", "ts": "x"}}
    assert service["reading_filled"] is True and same["sync"]["undo"] == []
    for change in ({"cost": 77.0}, {"notes": "New"}):
        out, _ = _import(state, services=[{"id": "s", "car_id": "c", **change}])
        service = out["services"]["s"]
        assert service["hk_completions"]["i"]["edit"] is True
        assert service["reading_filled"] is True
    for change in ({"reading": 1234.0}, {"date": "2026-01-15"}):
        out, _ = _import(state, services=[{"id": "s", "car_id": "c", **change}])
        service = out["services"]["s"]
        assert service["hk_completions"]["i"]["edit"] is True
        assert "reading_filled" not in service
    assert state == _linked(), "the import changed its input"


def test_an_import_that_takes_a_job_off_undoes_its_completion() -> None:
    out, _ = _import(_linked(), services=[{"id": "s", "car_id": "c", "items": []}])
    assert out["services"]["s"]["hk_completions"] == {}
    assert out["sync"] == {"undo": [{"task_id": "t", "ts": "x"}], "stock": []}


def test_the_state_of_a_sensor_stays_in_its_install() -> None:
    state = _garage()
    since = "2026-05-01T00:00:00+00:00"
    sensor = {"source": "entity", "entity_id": "sensor.a", "gone_since": since}
    state["cars"]["c"]["odometer"].update(sensor)
    repaired, changed = rec.repair(state, TODAY)
    assert changed == [] and repaired == state
    out, _ = _import(state, cars=[{"id": "c", "notes": "New"}])
    assert out["cars"]["c"]["odometer"]["gone_since"] == since
    typed = {"source": "manual", "entity_id": None}
    out, _ = _import(state, cars=[{"id": "c", "odometer": typed}])
    assert "gone_since" not in out["cars"]["c"]["odometer"]
    car = ie.export_document(state, "x")["data"]["cars"][0]
    plan = ie.plan_import(
        m.empty_state(),
        {"format": 1, "data": {"cars": [car]}},
        entity_ids={"sensor.a"},
        today=TODAY,
    )
    odometer = plan["writes"]["cars"]["c"]["odometer"]
    assert odometer["entity_id"] == "sensor.a" and "gone_since" not in odometer
    bad = {**state["cars"]["c"]["odometer"], "gone_since": "soon"}
    state["cars"]["c"]["odometer"] = bad
    repaired, changed = rec.repair(state, TODAY)
    assert changed == ["cars.c.odometer"]
    assert "gone_since" not in repaired["cars"]["c"]["odometer"]


def test_a_part_of_the_start_keeps_the_other_part() -> None:
    state = _garage()
    state["items"]["i"]["start"] = {"date": "2026-01-02", "reading": 500.0}
    start = {"id": "i", "car_id": "c", "start": {"reading": 900}}
    out, _ = _import(state, items=[start])
    assert out["items"]["i"]["start"] == {"date": "2026-01-02", "reading": 900.0}


def test_the_repair_computes_last_done_again() -> None:
    state = _garage()
    good = copy.deepcopy(state)
    assert good["items"]["i"]["last_done"]["service_id"] == "s"
    state["items"]["i"]["last_done"] = None
    repaired, changed = rec.repair(state, TODAY)
    assert repaired == good
    # It follows from the history, so an admin has nothing to check.
    assert changed == []


EXTREME = ["0001-01-01T00:00:00+14:00", "9999-12-31T23:59:59-12:00"]


@given(documents(), st.sampled_from(EXTREME))
def test_a_load_corrects_each_extreme_date(state: dict, ts: str) -> None:
    good = copy.deepcopy(state)
    day = ts[:10]
    for car_id, car in state["cars"].items():
        state["readings"][car_id].append(_reading(ts, 7.0))
        car["odometer"]["updated"] = ts
        car["first_registered"] = car["created"] = day
    for item in state["items"].values():
        item["start"] = {**item["start"], "date": day, "ts": ts}
        if item["kind"] == "date":
            item["due_date"] = day
    for service in state["services"].values():
        service["date"], service["logged"] = day, ts
    _, report = _import(m.empty_state(), **ie.export_document(state, "x")["data"])
    assert report["ok"] is (not state["cars"])
    fixed, _ = rec.repair(state, TODAY)
    for section in m.RECORD_SECTIONS:
        assert fixed[section].keys() == good[section].keys(), "no record goes away"
    assert day not in str(fixed) and ts not in str(fixed)
    assert rec.repair(fixed, TODAY) == (fixed, [])
    pr.project_state(fixed, today=TODAY, tab=True, revision=1)
    _, report = _import(m.empty_state(), **ie.export_document(fixed, "x")["data"])
    assert report["ok"]


@pytest.mark.parametrize("zone", ["UTC", "Pacific/Tongatapu", "Etc/GMT+12"])
@pytest.mark.parametrize("day", ["1900-01-01", "2999-12-31"])
def test_the_first_and_the_last_date_have_a_time_in_each_zone(day, zone) -> None:
    service = {"date": day, "logged": None}
    ts = tp.completed_at(service, ZoneInfo(zone))
    assert (
        tp.instant(ts) != day and tp.local_date(tp.instant(ts), ZoneInfo(zone)) == day
    )
    assert m.date_field({"d": day}, "d") == day


@pytest.mark.parametrize("day", ["1899-12-31", "3000-01-01"])
def test_a_date_has_a_first_and_a_last_year(day) -> None:
    with pytest.raises(m.CarKeeperError) as info:
        m.date_field({"d": day}, "d")
    assert info.value.key == "out_of_range"
    assert info.value.placeholders == {
        "field": "d",
        "low": "1900-01-01",
        "high": "2999-12-31",
    }


def test_an_import_sorts_the_readings_by_their_time() -> None:
    state = m.empty_state()
    summer = {"ts": "2026-11-01T01:50:00-07:00", "value": 1, "source": "manual"}
    winter = {"ts": "2026-11-01T01:10:00-08:00", "value": 2, "source": "manual"}
    state["cars"]["c"] = m.build_car(
        {"name": "Car"}, car_id="c", today="2026-10-01", default_unit="km"
    )
    state["readings"]["c"] = [summer]
    exported = ie.export_document(state, VERSION)
    exported["data"]["readings"]["c"] = [winter]
    plan = ie.plan_import(state, exported, entity_ids=set(), today=TODAY)
    assert [row["value"] for row in plan["readings"]["c"]] == [1, 2]


def test_a_new_date_of_a_start_drops_the_time_of_its_completion() -> None:
    state = _garage()
    new, at = "2026-01-05", "2026-02-01T18:00:00-08:00"
    start = {"date": "2026-02-01", "reading": 500.0, "done": True, "ts": at}
    state["items"]["i"]["start"] = start
    assert rec.repair(state, TODAY)[1] == []
    for part, want in (
        ({"reading": 600.0}, {**start, "reading": 600.0}),
        ({"date": "2026-02-01"}, start),
        (
            {"date": "2026-01-05"},
            {"date": "2026-01-05", "reading": 500.0, "done": True},
        ),
        ({"date": new, "ts": "2026-01-05T09:00:00-08:00"}, None),
    ):
        out, report = _import(state, items=[{"id": "i", "car_id": "c", "start": part}])
        assert report["ok"]
        assert out["items"]["i"]["start"] == (want or {**start, **part})
    state["items"]["i"]["start"] = {**start, "ts": "soon"}
    repaired, changed = rec.repair(state, TODAY)
    assert changed == ["items.i.start"] and "ts" not in repaired["items"]["i"]["start"]


def test_a_load_corrects_a_starter_job_with_no_interval() -> None:
    state = _garage()
    bad = {"km": None, "months": None}
    state["settings"]["templates"] = {
        "engine_oil": {**bad, "enabled": False},
        "coolant": bad,
        "wipers": {"months": 6},
    }
    repaired, changed = rec.repair(state, TODAY)
    assert changed == ["settings.templates"]
    assert repaired["settings"]["templates"] == {
        "engine_oil": {"enabled": False},
        "wipers": {"months": 6},
    }


def test_a_document_of_an_older_version_needs_no_repair() -> None:
    state = _garage()
    state["items"]["i"]["start"] = {"date": "2026-02-01", "reading": 500.0}
    state["items"]["i"].pop("hk_due", None)
    repaired, changed = rec.repair(state, TODAY)
    assert changed == []
    assert repaired["items"]["i"]["hk_due"] is None
    assert "done" not in repaired["items"]["i"]["start"]


def _numbers(record: dict, path: tuple = ()) -> dict[tuple, float]:
    """Each number of a record by its path."""
    out = {}
    for key, value in record.items():
        if isinstance(value, dict):
            out.update(_numbers(value, (*path, key)))
        elif isinstance(value, int | float) and not isinstance(value, bool):
            out[*path, key] = value
    return out


def test_an_import_converts_the_same_fields_as_a_change_of_the_unit() -> None:
    state = _garage()
    state["cars"]["c"]["odometer"].update(value=90000.0, offset=500.0, lower=700.0)
    state["cars"]["c"]["lead_distance"] = 1000
    state["items"]["i"].update(interval_distance=10000, lead_distance=900, lead_days=9)
    state["items"]["i"]["start"] = {"date": "2026-01-02", "reading": 800.0}
    state["services"]["s"].update(reading=60000.0, cost=40.0)
    state["readings"]["c"] = [_reading("2026-01-01T00:00:00+00:00", 90000.0)]
    new = copy.deepcopy(state)
    document.change_unit(new, copy.deepcopy(new["cars"]["c"]), "mi")
    records = [
        (ie.export_document(s, "x")["data"][name][0], name)
        for name in ("cars", "items", "services")
        for s in (state, new)
    ]
    rows = [(s["readings"]["c"][0], "readings") for s in (state, new)]
    paths = set()
    for (old, name), (converted, _) in zip(
        [*records[::2], rows[0]], [*records[1::2], rows[1]], strict=True
    ):
        before, after = _numbers(old), _numbers(converted)
        assert _numbers(ie._convert(old, "km", "mi")) == after, name
        paths |= {path for path, value in after.items() if value != before[path]}
    # Each field of the 3 lists is in this document, so none can leave a list unseen.
    assert {path[-1] for path in paths} == {*ie._INTERVALS, *ie._READINGS}
    assert {path[0] for path in paths if len(path) > 1} == set(ie._NESTED)
