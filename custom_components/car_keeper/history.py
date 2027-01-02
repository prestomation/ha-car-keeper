"""The service history: which service did each job last, and the moves of stock.

A service record can do many jobs. ``last_done`` of a job is the latest service
that did it: the latest date, then the highest reading, then the latest time of
logging. A service with an earlier date goes in the history and does not move
``last_done`` back. A change or a delete of a service computes ``last_done``
again, so the value always follows from the history (:func:`last_done`).

**The reading of a service with no reading.** A job with a distance interval needs the
reading of its last service, or it has no distance limit. So ``last_done`` of a service
with no reading takes the best reading that Car Keeper knows for that date
(:func:`reading_at`). The service record itself stays as the user typed it. The best
reading is the last one on or before the date. The car had that distance or more, so the
job is due too early and never too late. With no earlier reading, there is none: a later
one is too high, and the job would be due too late. Then the job has only its time
limit. An admin correction to a lower value removes each higher reading before it,
because that reading was wrong or came from the old instrument cluster.

A service can use parts. :func:`stock_moves` gives the change of each part count
between 2 versions of a service, so an edit or a delete gives the parts back.

This module is pure. It imports no Home Assistant code.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Mapping
from typing import Any


def moment(ts: Any) -> float:
    """The time *ts* as a number that sorts. Text with no time sorts first.

    The text of a time does not sort: at the end of summer time, 01:10 in winter time is
    later than 01:50 in summer time.
    """
    try:
        when = dt.datetime.fromisoformat(str(ts))
    except ValueError:
        return float("-inf")
    return when.replace(tzinfo=when.tzinfo or dt.UTC).timestamp()


def _order(service: Mapping[str, Any]) -> tuple[str, float, float]:
    reading = service.get("reading")
    return (
        str(service["date"]),
        float(reading) if reading is not None else -1.0,
        moment(service.get("logged")),
    )


def reading_at(
    day: str,
    readings: Iterable[Mapping[str, Any]],
    services: Iterable[Mapping[str, Any]] = (),
    start: Mapping[str, Any] | None = None,
) -> float | None:
    """The best known reading of a car on *day*, or None with none on or before it.

    *readings* are the readings of the car and *services* its service records. *start*
    is the ``start`` of a job, which the user can type. The module text gives the rule.
    """
    # The time puts the points of 1 day in order. A service and a start have no time, so
    # a stored reading of the same day wins.
    never = float("-inf")
    points: list[tuple[str, float, float, bool]] = [
        (
            str(r["ts"])[:10],
            moment(r["ts"]),
            float(r["value"]),
            r.get("source") == "correction",
        )
        for r in readings
    ]
    dated = [*services, *([start] if start else [])]
    points += [
        (str(s["date"]), never, float(s["reading"]), False)
        for s in dated
        if s.get("date") and s.get("reading") is not None
    ]
    known: list[tuple[str, float]] = []
    for date, _, value, correction in sorted(points):
        if correction:
            known = [p for p in known if p[1] <= value]
        known.append((date, value))
    return next((value for date, value in reversed(known) if date <= day), None)


def last_done(
    item_id: str, services: Iterable[Mapping[str, Any]]
) -> dict[str, Any] | None:
    """The latest service that did *item_id*, as ``{date, reading, service_id}``."""
    done = [s for s in services if item_id in (s.get("items") or [])]
    if not done:
        return None
    latest = max(done, key=_order)
    return {
        "date": latest["date"],
        "reading": latest.get("reading"),
        "service_id": latest["id"],
    }


def refresh(
    items: Mapping[str, dict[str, Any]],
    services: Mapping[str, Mapping[str, Any]],
    item_ids: Iterable[str],
    readings: Mapping[str, Iterable[Mapping[str, Any]]] | None = None,
) -> dict[str, dict[str, Any]]:
    """The items of *item_ids* whose ``last_done`` changes, with the new value.

    *readings* holds the readings of each car. A last service with no reading takes the
    reading of its date from them (:func:`reading_at`).
    """
    out: dict[str, dict[str, Any]] = {}
    for item_id in item_ids:
        item = items.get(item_id)
        if item is None:
            continue
        value = last_done(item_id, services.values())
        if value is not None and value["reading"] is None:
            car_id = item.get("car_id")
            value["reading"] = reading_at(
                value["date"],
                (readings or {}).get(str(car_id)) or [],
                [s for s in services.values() if s.get("car_id") == car_id],
                item.get("start"),
            )
        if item.get("last_done") != value:
            out[item_id] = {**item, "last_done": value}
    return out


def _part_key(part: Mapping[str, Any]) -> tuple[str, str]:
    return (str(part["asset_id"]), str(part["part_id"]))


def stock_moves(
    before: Iterable[Mapping[str, Any]], after: Iterable[Mapping[str, Any]]
) -> dict[tuple[str, str], float]:
    """The change of each part count from *before* to *after*.

    Each list holds ``{asset_id, part_id, quantity}``. A part that a service uses
    more of has a negative change. A part that is not used any more comes back.
    A part with no change is not in the reply.
    """
    count: dict[tuple[str, str], float] = {}
    for part in before:
        key = _part_key(part)
        count[key] = count.get(key, 0.0) + float(part.get("quantity") or 0)
    for part in after:
        key = _part_key(part)
        count[key] = count.get(key, 0.0) - float(part.get("quantity") or 0)
    return {key: value for key, value in count.items() if value}


#: The fields of a service that its Home Keeper completions hold, and the jobs, because
#: the cost is on 1 job only.
COMPLETION_FIELDS = ("date", "reading", "items", "notes", "who", "cost")


def completion_view(service: Mapping[str, Any]) -> dict[str, Any]:
    """The values of *service* that its Home Keeper completions hold."""
    return {
        key: list(value) if isinstance(value, list) else value
        for key, value in ((k, service.get(k)) for k in COMPLETION_FIELDS)
    }


def mark_edited(
    completion: dict[str, Any], seen: Mapping[str, Any], now: Mapping[str, Any]
) -> None:
    """Ask the sync to write *completion* again, after a change of its service.

    *seen* and *now* are the :func:`completion_view` before and after the change.
    ``old_cost`` keeps the cost that Home Keeper can still have, so the sync knows it
    from a cost of a Home Keeper user.
    """
    completion["edit"] = True
    if seen["cost"] is not None and seen["cost"] != now["cost"]:
        completion.setdefault("old_cost", seen["cost"])
