"""The rules of 1 pass of the Home Keeper sync, with no call and no clock.

``task_plan.py`` says which steps make Home Keeper the same as Car Keeper. This module
says how to run them, and how to read the events that come back:

- :class:`StepLog`: the order of the steps, and the steps that wait after a failure.
- :func:`task_actions` and :func:`asset_actions`: the Home Keeper calls and the store
  writes of 1 step, in their order.
- :class:`Completions`: which Home Keeper event is a change of the user, and what it is.
  A move comes as an undo and a completion.

``hk_sync.py`` runs these rules with the real services, and the stateful unit test runs
the same rules with a model of Home Keeper. So a test cannot pass with a copy of a rule.

This module is pure. It imports no Home Assistant code.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Collection, Generator, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from . import task_plan
from .const import DOMAIN, HOME_KEEPER_ORIGIN, ORIGIN

Step = dict[str, Any]
Plan = Mapping[str, list[Step]]

#: A step of the key does not run after a failed step of the value on the same task.
#:
#: - A replay on a task that still has its part links takes parts from the stock.
#: - A new completion on a task with no part links takes no parts, and the parts are
#:   never taken later.
#: - A task has a date to move only when it has the type of its job.
NEEDS = {"replays": "clears", "completes": "consumables", "defers": "updates"}
#: A task with a failed step of these goes in ``stuck`` for the next plans of the pass.
REPLAY_STEPS = ("clears", "replays")
#: The time that the new completions of a task wait for its part links. After it, they
#: take the links that the task has, because a service that never comes is worse than a
#: wrong stock. A ``clears`` step has no limit: Home Keeper refuses no empty list.
LINKS_WAIT = dt.timedelta(hours=1)


class StepLog:
    """The failed steps of 1 pass, and the steps that wait for them."""

    def __init__(self, free: Collection[str] = ()) -> None:
        #: The tasks whose completions do not wait for the part links (:func:`free`).
        self.free = free
        #: The tasks that did not take their part links in this pass.
        self.unlinked: set[str] = set()
        #: The text of each failed step, with its error. It waits for the next pass.
        self.failed: dict[str, str] = {}
        #: The tasks with a failed step of :data:`REPLAY_STEPS`.
        self.stuck: set[str] = set()
        self._broken: set[tuple[str, str]] = set()

    def run(
        self, plan: Plan, text: Callable[[str, Step], str]
    ) -> Iterator[tuple[str, Step, str]]:
        """Each step of *plan* to run now, as ``(kind, step, text)``.

        The caller runs the step before it asks for the next one, and calls
        :meth:`broke` when it fails. Then the steps that need it do not come.
        """
        self._broken = set()
        for kind, steps in plan.items():
            for step in steps:
                name = text(kind, step)
                task_id = str(step.get("task_id"))
                waits = (NEEDS.get(kind), task_id) in self._broken and not (
                    kind == "completes" and task_id in self.free
                )
                if name in self.failed or waits:
                    self._broken.add((kind, task_id))
                else:
                    yield kind, step, name

    def is_done(self, plan: Plan, text: Callable[[str, Step], str]) -> bool:
        """Whether *plan* has no step that can run in this pass."""
        return next(self.run(plan, text), None) is None

    def broke(self, kind: str, step: Step, text: str, error: str) -> None:
        """The step that :meth:`run` gave last failed."""
        task_id = str(step.get("task_id"))
        self.failed[text] = error
        self._broken.add((kind, task_id))
        if kind in REPLAY_STEPS:
            self.stuck.add(task_id)
        if kind == "consumables":
            self.unlinked.add(task_id)


def since(
    before: Mapping[str, dt.datetime], log: StepLog, now: dt.datetime
) -> dict[str, dt.datetime]:
    """The tasks with no part links after the pass of *log*, and when that began.

    *before* is the reply for the pass before it, and *now* the time of this pass.
    """
    return {task_id: before.get(task_id, now) for task_id in log.unlinked}


def free(waits: Mapping[str, dt.datetime], now: dt.datetime) -> set[str]:
    """The tasks of :func:`since` that had no part links for :data:`LINKS_WAIT`."""
    return {task_id for task_id, start in waits.items() if now - start >= LINKS_WAIT}


# ── The calls of a step ──────────────────────────────────────────────────────


@dataclass(frozen=True)
class Call:
    """A Home Keeper service call."""

    service: str
    data: dict[str, Any]
    response: bool = False


@dataclass(frozen=True)
class Write:
    """A write of the sync to the store: a method of ``CarStore``."""

    method: str
    args: tuple[Any, ...]
    kwargs: dict[str, Any] = field(default_factory=dict)


#: The actions of a step, in their order. The caller sends the reply of each one back.
Actions = Generator[Call | Write, Any, None]


def asset_actions(kind: str, step: Step) -> Actions:
    """The actions of a step of ``task_plan.plan_assets``."""
    match kind:
        case "adds":
            yield Call("add_asset", step["fields"])
        case "binds":
            yield _keep("cars", step["car_id"], hk_asset_id=step["asset_id"])
        case "updates":
            asset = {"asset_id": step["asset_id"]}
            fields = dict(step["fields"])
            if "name" in fields:
                name = fields.pop("name")
                yield Call("update_managed_asset", {**asset, "name": name})
            if fields:
                yield Call("update_asset", {**asset, **fields})
        case "releases":
            yield Call(
                "update_asset", {"asset_id": step["asset_id"], "managed_by": None}
            )


def task_actions(kind: str, step: Step) -> Actions:
    """The actions of a step of ``task_plan.plan_tasks``."""
    match kind:
        case "deletes":
            yield Call("delete_task", {"task_id": step["task_id"], "force": True})
        case "unlinks":
            yield Write("unlink_task", (step["item_id"],))
        case "forgets":
            yield Write(
                "forget_task", (step["item_id"],), {"origin": HOME_KEEPER_ORIGIN}
            )
        case "adds":
            reply = yield Call("add_task", step["fields"], response=True)
            yield _keep("items", step["item_id"], hk_task_id=reply["task_id"])
        case "binds":
            yield _keep("items", step["item_id"], hk_task_id=step["task_id"])
        case "updates" | "arms":
            yield Call("update_task", {"task_id": step["task_id"], **step["fields"]})
        case "marks":
            yield _keep("items", step["item_id"], hk_due=None)
        case "defers":
            # A lost reply leaves no mark, so the next pass sends the date again.
            yield _keep("items", step["item_id"], hk_due=None)
            yield Call(
                "snooze_task",
                {"task_id": step["task_id"], "until": step["until"], "origin": ORIGIN},
            )
            yield _keep("items", step["item_id"], hk_due=step["mark"])
        case "records":
            yield _hold(step, step["completion"])
        case "edits":
            yield from _edit(step)
        case "unseeds":
            yield Call("delete_completion", {**step, "origin": ORIGIN})
        case "clears" | "consumables":
            yield Call("set_task_consumable", step)
        case "replays" | "completes":
            # The reply of a call can be lost, and then the user can delete the service.
            # So the service knows the time of its completion before the call.
            if step["service_id"] is not None:
                yield _hold(step, {**step["completion"], "open": True})
            yield Call("complete_task", {**step["fields"], "origin": ORIGIN})
            if step["service_id"] is not None:
                yield _hold(step, step["completion"])
        case "meters":
            yield Call("set_task_meter", step)


def _keep(section: str, record_id: str, **values: Any) -> Write:
    return Write("set_bookkeeping", (section, record_id), values)


def _hold(step: Step, completion: dict[str, Any]) -> Write:
    """Write the completion of a step to its service."""
    guess = step.get("guess")
    return Write(
        "set_completion",
        (
            step["service_id"],
            step["item_id"],
            completion if guess is None else {**completion, "guess": guess},
        ),
        {"seen": step["seen"]},
    )


def _edit(step: Step) -> Actions:
    """Move a completion, change its fields, and write its time to the service."""
    task_id, ts = step["task_id"], step["ts"]
    if step["move_to"]:
        # The service knows the 2 times, also when a reply does not come.
        new = {"task_id": task_id, "ts": step["move_to"], "edit": True, "was": ts}
        if step.get("old_cost") is not None:
            new["old_cost"] = step["old_cost"]
        yield _hold(step, new)
        yield Call(
            "move_completion",
            {"task_id": task_id, "old_ts": ts, "new_completed_at": step["move_to"]},
        )
        ts = step["move_to"]
    if step["fields"] is not None:
        yield Call(
            "update_completion", {"task_id": task_id, "ts": ts, **step["fields"]}
        )
    if step["service_id"] is not None:
        stale = {"stale": True} if step.get("stale") else {}
        yield _hold(step, {"task_id": task_id, "ts": ts, **stale})


# ── The events ───────────────────────────────────────────────────────────────


def item_id_of(data: Mapping[str, Any]) -> str | None:
    """The job of a Home Keeper task event, or None for a task of another owner."""
    source = (data.get("source") or {}).get(DOMAIN) or {}
    item_id = source.get("item_id")
    return item_id if isinstance(item_id, str) else None


class Completions:
    """Reads the events of the completions of Home Keeper.

    Home Keeper takes no origin for a move and an edit of a completion, so
    :meth:`own` remembers the ones of the sync while they run.
    """

    def __init__(self) -> None:
        # The completions ``(task_id, instant)`` that the sync moves or edits now.
        self._own: set[tuple[str, str]] = set()
        # The completions that Home Keeper undid in this turn of the loop.
        self._undone: dict[str, list[str]] = {}

    @contextmanager
    def own(self, kind: str, step: Step) -> Iterator[None]:
        """The time in which the sync runs *step*."""
        times = (step["ts"], step["move_to"]) if kind == "edits" else ()
        keys = {(str(step["task_id"]), task_plan.instant(t)) for t in times if t}
        self._own |= keys
        try:
            yield
        finally:
            self._own -= keys

    def is_own(self, data: Mapping[str, Any], ts: Any) -> bool:
        """Whether an event is of a change of the sync, or of no Car Keeper task."""
        key = (str(data.get("task_id")), task_plan.instant(ts))
        return (
            data.get("origin") == ORIGIN or item_id_of(data) is None or key in self._own
        )

    def completed(
        self, state: Mapping[str, Any], data: Mapping[str, Any], tz: dt.tzinfo
    ) -> tuple[str, str, str] | None:
        """What a completion is, as ``(kind, item_id, service_id)``, or None.

        - ``log``: a user completed the task. There is no service yet.
        - ``change``: a user moved the completion of a service.
        - ``start``: a user moved the completion of the start of the job.
        """
        item_id = item_id_of(data)
        if self.is_own(data, data.get("completed_at")) or item_id is None:
            return None
        task_id = str(data.get("task_id"))
        undone = self._undone.get(task_id)
        # A move sends its undo immediately before this event.
        old = undone.pop() if undone else None
        if old is not None:
            found = self.held(state, item_id, task_id, old, tz)
            if found is not None:
                return found
        return ("log", item_id, "") if item_id in state["items"] else None

    @staticmethod
    def held(
        state: Mapping[str, Any], item_id: str, task_id: str, ts: str, tz: dt.tzinfo
    ) -> tuple[str, str, str] | None:
        """What Car Keeper has for the completion at *ts*: ``change`` or ``start``."""
        service = task_plan.holder(state, task_id, ts)
        if service is not None:
            return "change", service[1], str(service[0]["id"])
        item = state["items"].get(item_id)
        if item is not None and task_plan.is_start(item, ts, tz):
            return "start", item_id, ""
        return None

    def uncompleted(self, data: Mapping[str, Any]) -> tuple[str, str, str] | None:
        """An undo of a user, as ``(item_id, task_id, ts)``, or None for the others.

        It can be the first half of a move. So wait 1 turn of the event loop, then ask
        :meth:`is_undone`.
        """
        ts, item_id = str(data.get("ts")), item_id_of(data)
        if self.is_own(data, ts) or item_id is None:
            return None
        task_id = str(data.get("task_id"))
        self._undone.setdefault(task_id, []).append(ts)
        return item_id, task_id, ts

    def is_undone(self, task_id: str, ts: str) -> bool:
        """Whether no completion came after the undo. Ask this 1 time."""
        undone = self._undone.get(task_id) or []
        if ts not in undone:
            return False
        undone.remove(ts)
        return True
