"""The name or the ID of a record in the fields of a service call.

A person who writes an automation knows the name of a car, and an integration keeps
its ID. So 1 field takes both, with the rule of ``home_keeper/resolve.py``: the ID
first, then the exact name, then the name with no regard for case and spaces at the
ends. 2 records with the same name are an error that gives both IDs, because a guess
could change the wrong car.

:func:`call_data` is the only place that reads a name. ``services.async_run`` calls it
for each service and for its websocket twin. ``service_id`` and ``item_id`` stay IDs: a
service record has no name, and most cars have the same job names.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .models import CarKeeperError


def normalize(name: Any) -> str:
    """A name with no regard for case and spaces at the ends. The import uses it too."""
    return str(name or "").strip().casefold()


def record_id(records: Mapping[str, Mapping[str, Any]], given: str, kind: str) -> str:
    """The ID of the 1 record that *given* names, by ID and then by name.

    *kind* is ``car`` or ``item``, for the error.
    """
    if given in records:
        return given
    wanted = normalize(given)
    exact = [i for i, r in records.items() if r["name"] == given]
    near = [i for i, r in records.items() if wanted and normalize(r["name"]) == wanted]
    found = exact or near
    if not found:
        raise CarKeeperError(f"{kind}_not_found", id=given)
    if len(found) > 1:
        raise CarKeeperError(
            f"{kind}_ambiguous", name=given, ids=", ".join(sorted(found))
        )
    return found[0]


def call_data(state: Mapping[str, Any], data: Mapping[str, Any]) -> dict[str, Any]:
    """The *data* of a call with the ID of the car and of each job in ``items``.

    A job name is a name of a job of the car of the call, or of the car of the service
    record that the call changes. An empty ``car_id`` stays as it is.
    """
    out = dict(data)
    car_id = None
    if data.get("car_id"):
        car_id = out["car_id"] = record_id(state["cars"], data["car_id"], "car")
    elif data.get("service_id") in state["services"]:
        car_id = state["services"][data["service_id"]]["car_id"]
    if data.get("items") and car_id is not None:
        jobs = {i: r for i, r in state["items"].items() if r["car_id"] == car_id}
        out["items"] = [record_id(jobs, given, "item") for given in data["items"]]
    return out
