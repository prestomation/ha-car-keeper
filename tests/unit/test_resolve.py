"""Unit tests for the name or the ID of a record in the fields of a service call."""

from __future__ import annotations

import ex.models as m
import ex.resolve as r
import pytest
from hypothesis import given
from hypothesis import strategies as st

CARS = {
    "a1": {"name": "Civic"},
    "b2": {"name": "civic"},
    "c3": {"name": "Model 3"},
    "d4": {"name": "a1"},
}
STATE = {
    "cars": CARS,
    "items": {
        "j1": {"car_id": "a1", "name": "Oil"},
        "j2": {"car_id": "c3", "name": "Oil"},
        "j3": {"car_id": "c3", "name": "Belt"},
    },
    "services": {"s1": {"car_id": "c3"}},
}


@pytest.mark.parametrize(
    ("given_name", "found"),
    [
        ("a1", "a1"),  # The ID wins over the car with the name "a1".
        ("Civic", "a1"),  # The exact name wins over the other case.
        ("civic", "b2"),
        ("model 3", "c3"),
        ("  MODEL 3 ", "c3"),
        ("A1", "d4"),
    ],
)
def test_the_id_then_the_exact_name_then_the_near_name(given_name, found) -> None:
    assert r.record_id(CARS, given_name, "car") == found


@pytest.mark.parametrize("wrong", ["Civi", "Model3", "", "  "])
def test_no_match_is_an_error_with_the_given_text(wrong) -> None:
    with pytest.raises(m.CarKeeperError) as info:
        r.record_id({**CARS, "e5": {"name": " "}}, wrong, "item")
    assert info.value.key == "item_not_found"
    assert info.value.placeholders == {"id": wrong}


@pytest.mark.parametrize("names", [("Civic", "civic"), ("CIVIC", "CIVIC")])
def test_2_matches_are_an_error_with_both_ids(names) -> None:
    cars = {"z9": {"name": names[0]}, "a1": {"name": names[1]}}
    with pytest.raises(m.CarKeeperError) as info:
        r.record_id(cars, "CIVIC", "car")
    assert info.value.key == "car_ambiguous"
    assert info.value.placeholders == {"name": "CIVIC", "ids": "a1, z9"}


def test_normalize() -> None:
    assert r.normalize("  Straße ") == "strasse"
    assert r.normalize(None) == ""


@pytest.mark.parametrize(
    ("data", "out"),
    [
        ({"car_id": "model 3", "items": ["oil"]}, {"car_id": "c3", "items": ["j2"]}),
        ({"car_id": "Civic", "items": ["j1"]}, {"car_id": "a1", "items": ["j1"]}),
        # A job of a changed record is a job of the car of that record.
        (
            {"service_id": "s1", "items": ["belt", "Oil"]},
            {"service_id": "s1", "items": ["j3", "j2"]},
        ),
        ({"service_id": "s1", "items": []}, {"service_id": "s1", "items": []}),
        # The handler gives the error for an unknown record.
        ({"service_id": "no", "items": ["x"]}, {"service_id": "no", "items": ["x"]}),
        ({"car_id": ""}, {"car_id": ""}),
        ({"name": "Civic"}, {"name": "Civic"}),
        ({"item_id": "Oil"}, {"item_id": "Oil"}),
    ],
)
def test_call_data(data, out) -> None:
    before = {k: list(v) if isinstance(v, list) else v for k, v in data.items()}
    assert r.call_data(STATE, data) == out
    assert data == before


@pytest.mark.parametrize("job", ["Belt", "j3"])
def test_a_job_of_another_car_is_an_error(job) -> None:
    with pytest.raises(m.CarKeeperError) as info:
        r.call_data(STATE, {"car_id": "a1", "items": [job]})
    assert info.value.key == "item_not_found"
    assert info.value.placeholders == {"id": job}


_NAMES = st.sampled_from(
    ["Straße", "STRASSE", "Civic", "civic", " CIVIC ", "Golf", "golf", "k0", "K1"]
)


@given(names=st.lists(_NAMES, max_size=4), wanted=_NAMES)
def test_a_name_gives_the_only_match_or_an_error(names, wanted) -> None:
    """The result never depends on the order, and is never a guess."""
    cars = {f"k{i}": {"name": name} for i, name in enumerate(names)}
    exact = sorted(i for i, c in cars.items() if c["name"] == wanted)
    folded = wanted.strip().casefold()
    near = sorted(i for i, c in cars.items() if c["name"].strip().casefold() == folded)
    found = [wanted] if wanted in cars else exact or near
    for order in (cars, dict(reversed(cars.items()))):
        if len(found) == 1:
            assert r.record_id(order, wanted, "car") == found[0]
            continue
        with pytest.raises(m.CarKeeperError) as info:
            r.record_id(order, wanted, "car")
        if found:
            assert info.value.placeholders["ids"] == ", ".join(found)
        else:
            assert info.value.key == "car_not_found"


@given(ids=st.lists(st.sampled_from(list(CARS)), max_size=1))
def test_an_id_resolves_to_itself(ids) -> None:
    """A call that gives IDs, as each call did before, is never changed."""
    data = {"car_id": ids[0]} if ids else {}
    assert r.call_data(STATE, data) == data
