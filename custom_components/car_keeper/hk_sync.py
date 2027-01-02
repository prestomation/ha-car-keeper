"""The sync with Home Keeper: an appliance for each car, a task for each job.

``task_plan.py`` decides the steps and their order. This module reads Home Keeper, runs
the steps with the Home Keeper services, and follows the Home Keeper task events:

- A completion in Home Keeper adds a service record in Car Keeper.
- An undone completion in Home Keeper takes the job off its service record.
- A completion that a user moves or edits changes its service record. Home Keeper sends
  a move as an undo and a completion, in 1 turn of the event loop.
- A deleted task makes a pass, which stops the task of the job.

Each call sends the origin ``car_keeper``, and the listeners ignore an event with that
origin, so a change never comes back as a loop. Home Keeper takes no origin for a move
and an edit of a completion, so the sync remembers its own ones while they run. A pass
runs at start, when Home Keeper becomes available, and after each store change. 1 pass
runs at a time, and a change while it runs makes 1 more pass.

**Errors.** Each step is on its own. A step that fails is logged 1 time, the other steps
go on, and a later pass tries it again (:data:`RETRY_S`). Each call has a time limit, so
a call that hangs does not hold the lock.

A pass never holds the event loop. Each Home Keeper call and each store write is a
step, and the pass yields to the loop after each step. A service call or a store
write can finish without a real wait, so without the yield a big pass runs as 1
long step of the loop.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from collections.abc import Awaitable, Callable, Coroutine
from typing import TYPE_CHECKING, Any

import voluptuous as vol
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    HassJob,
    HomeAssistant,
    callback,
)
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from . import projections, schedule, task_plan
from .const import DOMAIN, HOME_KEEPER_DOMAIN, HOME_KEEPER_ORIGIN, ORIGIN
from .entity import find_device
from .models import CarKeeperError

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry

    from .home_keeper import HomeKeeperLink
    from .store import CarStore

_LOGGER = logging.getLogger(__name__)

EVENT_TASK_COMPLETED = f"{HOME_KEEPER_DOMAIN}_task_completed"
EVENT_TASK_UNCOMPLETED = f"{HOME_KEEPER_DOMAIN}_task_uncompleted"
EVENT_TASK_DELETED = f"{HOME_KEEPER_DOMAIN}_task_deleted"
EVENT_COMPLETION_UPDATED = f"{HOME_KEEPER_DOMAIN}_task_completion_updated"

#: The Home Keeper services that a pass needs.
REQUIRED_SERVICES = (
    "list_tasks",
    "list_assets",
    "add_task",
    "update_task",
    "delete_task",
    "complete_task",
    "delete_completion",
    "update_completion",
    "move_completion",
    "set_task_meter",
    "set_task_consumable",
    "add_asset",
    "update_asset",
    "update_managed_asset",
    "adjust_part_stock",
)
#: A pass plans again after its steps, up to this many times. A new task of a job with
#: old services needs the most: the task, the old completions, the part links, the next
#: due date and 1 empty plan.
MAX_ROUNDS = 8
#: The passes in a row that changes during a pass can ask for.
MAX_PASSES = 10
#: The seconds that Home Keeper has for 1 call.
CALL_TIMEOUT_S = 60.0
#: The seconds to the next pass after a failed step. Each failed pass doubles them, up
#: to :data:`RETRY_MAX_S`, because a step can fail for as long as the data is the same.
RETRY_S = 60.0
RETRY_MAX_S = 3600.0
#: What a Home Keeper call, or a reply with another shape, can raise.
FAILURES = (
    HomeAssistantError,
    LookupError,
    TimeoutError,
    TypeError,
    ValueError,
    vol.Invalid,
)
#: A part count moves before Home Keeper saves. So after a time limit it did move, and a
#: second call would move it again.
DONE_AFTER_TIMEOUT = frozenset({"stock"})


class HomeKeeperAway(HomeAssistantError):
    """Home Keeper has no loaded entry, such as in the time of a reload."""


def _item_id(data: dict[str, Any]) -> str | None:
    source = (data.get("source") or {}).get(DOMAIN) or {}
    item_id = source.get("item_id")
    return item_id if isinstance(item_id, str) else None


class HomeKeeperSync:
    """Runs the plan of ``task_plan`` against Home Keeper."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        store: CarStore,
        link: HomeKeeperLink,
    ) -> None:
        self._hass = hass
        self._entry = entry
        self._store = store
        self._link = link
        self._lock = asyncio.Lock()
        self._again = False
        # True when a change that the sync did not make came in during a round.
        self._outside = False
        # True while the sync writes its own bookkeeping to the store.
        self._writing = False
        self._unsubs: list[Any] = []
        #: The steps that failed in this pass, by their text, with the error.
        self._failed: dict[str, str] = {}
        # The failed steps that the log has.
        self._told: dict[str, str] = {}
        #: The tasks with a failed step of ``task_plan.REPLAY_STEPS`` in this pass.
        self._stuck: set[str] = set()
        self._retry: CALLBACK_TYPE | None = None
        self._retry_s = RETRY_S
        # The completions ``(task_id, instant)`` that the sync moves or edits now.
        self._own: set[tuple[str, str]] = set()
        # The completions that Home Keeper undid in this turn of the loop.
        self._undone: dict[str, list[str]] = {}
        # The links to a part that is gone that the log has.
        self._missing: set[tuple[str, str]] = set()
        #: The number of passes that ran. The tests read it.
        self.passes = 0

    @callback
    def async_start(self) -> None:
        """Listen to the store, the link and the Home Keeper events."""
        bus = self._hass.bus
        self._unsubs += [
            self._store.async_add_listener(self.schedule),
            self._link.async_add_listener(self.schedule),
            bus.async_listen(EVENT_TASK_COMPLETED, self._task_completed),
            bus.async_listen(EVENT_TASK_UNCOMPLETED, self._task_uncompleted),
            bus.async_listen(EVENT_TASK_DELETED, self._task_deleted),
            bus.async_listen(EVENT_COMPLETION_UPDATED, self._completion_updated),
            # A new car gets its device and its odometer sensor after the store
            # change. The appliance and the tasks wait for them.
            bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, self._registry_created),
            bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._registry_created),
        ]
        self.schedule()

    @callback
    def _registry_created(self, event: Event[Any]) -> None:
        if event.data.get("action") != "create":
            return
        if "device_id" in event.data:
            device = dr.async_get(self._hass).async_get(event.data["device_id"])
            ours = device is not None and any(
                domain == DOMAIN for domain, _ in device.identifiers
            )
        else:
            entity = er.async_get(self._hass).async_get(event.data["entity_id"])
            ours = entity is not None and entity.config_entry_id == self._entry.entry_id
        if ours:
            self.schedule()

    @callback
    def async_stop(self) -> None:
        """Stop the listeners."""
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        self._cancel_retry()

    @callback
    def _cancel_retry(self) -> None:
        if self._retry is not None:
            self._retry()
            self._retry = None

    @callback
    def _try_later(self) -> None:
        """Run a pass again after a failed step."""

        @callback
        def _again(_now: dt.datetime) -> None:
            self._retry = None
            self.schedule()

        self._cancel_retry()
        self._retry = async_call_later(
            self._hass, self._retry_s, HassJob(_again, cancel_on_shutdown=True)
        )
        self._retry_s = min(self._retry_s * 2, RETRY_MAX_S)

    @callback
    def schedule(self) -> None:
        """Run a pass soon. A pass that runs now runs again after it ends."""
        if self._lock.locked():
            self._again = True
            if not self._writing:
                self._outside = True
            return
        self._entry.async_create_background_task(
            self._hass, self.async_pass(), "car_keeper home keeper sync"
        )

    def _ready(self) -> bool:
        has = self._hass.services.has_service
        return self._link.available and all(
            has(HOME_KEEPER_DOMAIN, s) for s in REQUIRED_SERVICES
        )

    async def async_pass(self) -> None:
        """Make Home Keeper the same as Car Keeper."""
        async with self._lock:
            self._cancel_retry()
            self._failed = {}
            self._stuck = set()
            try:
                await self._passes()
            finally:
                self._told = self._failed
            if self._failed:
                self._try_later()
            else:
                self._retry_s = RETRY_S

    async def _passes(self) -> None:
        for _ in range(MAX_PASSES):
            self._again = False
            if not self._ready():
                return
            self.passes += 1
            try:
                await self._run()
            except FAILURES as err:
                self._fail("read Home Keeper", err)
                return
            if not self._again:
                return
        _LOGGER.warning("The Home Keeper sync stopped after %s passes", MAX_PASSES)

    def _fail(self, step: str, err: Exception) -> None:
        """Remember a failed step. The log has each failure 1 time."""
        text = repr(err)
        # An older Home Keeper reloads its entry after some changes. That is no error.
        is_known = isinstance(err, HomeKeeperAway) or self._told.get(step) == text
        level = logging.DEBUG if is_known else logging.WARNING
        if step not in self._failed:
            _LOGGER.log(
                level,
                "The Home Keeper sync cannot do this step: %s. The other steps go on, "
                "and this one is tried again in %d seconds: %s",
                step,
                self._retry_s,
                text,
            )
        self._failed[step] = text

    async def _call(
        self, service: str, data: dict[str, Any], *, response: bool = False
    ) -> Any:
        try:
            async with asyncio.timeout(CALL_TIMEOUT_S):
                return await self._hass.services.async_call(
                    HOME_KEEPER_DOMAIN,
                    service,
                    data,
                    blocking=True,
                    return_response=response,
                )
        except HomeAssistantError as err:
            if self._hass.config_entries.async_loaded_entries(HOME_KEEPER_DOMAIN):
                raise
            raise HomeKeeperAway(str(err)) from err
        finally:
            await asyncio.sleep(0)

    async def _run(self) -> None:
        await self._drain()
        for _ in range(MAX_ROUNDS):
            assets = (await self._call("list_assets", {}, response=True))["assets"]
            asset_plan = task_plan.plan_assets(
                self._store.state["cars"],
                assets,
                device_ids=self._device_ids(),
                entry_id=self._entry.entry_id,
            )
            tasks = (await self._call("list_tasks", {}, response=True))["tasks"]
            parts = task_plan.part_keys(assets)
            self._tell_missing(parts)
            plan = task_plan.plan_tasks(
                self._store.state,
                tasks,
                entity_ids=self._entity_ids(),
                device_ids=self._device_ids(),
                date_limits=self._date_limits(),
                shown=self._shown(),
                overdue=self._overdue(),
                entry_id=self._entry.entry_id,
                tz=dt_util.get_default_time_zone(),
                parts=parts,
                stuck=self._stuck,
            )
            steps = [
                (kind, step)
                for group in (asset_plan, plan)
                for kind, rows in group.items()
                for step in rows
                # A step that failed in this pass waits for the next pass.
                if self._text(group is asset_plan, kind, step) not in self._failed
            ]
            if not steps:
                return
            self._outside = False
            await self._apply(asset_plan, self._asset_step, is_asset=True)
            await self._apply(plan, self._task_step, is_asset=False)
            if self._outside:
                # A change from outside came in. The next pass plans from it.
                return
        _LOGGER.warning("The Home Keeper sync did not settle: %s", steps)

    def _text(self, is_asset: bool, kind: str, step: dict[str, Any]) -> str:
        """A step as the log shows it, with the name of its car and its job."""
        state = self._store.state
        item_id = step.get("item_id") or next(
            (
                i
                for i, item in state["items"].items()
                if step.get("task_id") and item.get("hk_task_id") == step["task_id"]
            ),
            None,
        )
        item = state["items"].get(item_id) or {}
        car = state["cars"].get(item.get("car_id") or step.get("car_id")) or {}
        names = " / ".join(str(r["name"]) for r in (car, item) if r.get("name"))
        # The service data of a step can be long and private, so the log has no data.
        ids = {k: v for k, v in step.items() if k.endswith("_id") and v}
        side = "appliances" if is_asset else "tasks"
        return f"{side}.{kind} of {names or '?'} {ids}"

    def _tell_missing(self, parts: set[tuple[str, str]]) -> None:
        """Log each link to a part that Home Keeper does not have, 1 time."""
        missing = set(task_plan.missing_parts(self._store.state, parts))
        for item_id, part_id in sorted(missing - self._missing):
            _LOGGER.warning(
                "The job %s has a part that is gone in Home Keeper: %s. Its task has "
                "the other parts",
                self._store.state["items"][item_id]["name"],
                part_id,
            )
        self._missing = missing

    # ── Inputs from the registries ───────────────────────────────────────────

    def _device_ids(self) -> dict[str, str | None]:
        devices = dr.async_get(self._hass)
        out: dict[str, str | None] = {}
        for car_id in self._store.state["cars"]:
            device = find_device(devices, car_id, self._entry.entry_id)
            out[car_id] = device.id if device else None
        return out

    def _entity_ids(self) -> dict[str, str | None]:
        registry = er.async_get(self._hass)
        return {
            car_id: registry.async_get_entity_id("sensor", DOMAIN, f"{car_id}_odometer")
            for car_id in self._store.state["cars"]
        }

    def _date_limits(self) -> dict[str, str | None]:
        state = self._store.state
        day = dt_util.now().date().isoformat()
        out: dict[str, str | None] = {}
        for item_id, item in state["items"].items():
            if item.get("kind") != "date" or item["car_id"] not in state["cars"]:
                continue
            daily = schedule.daily_distance(
                state["readings"].get(item["car_id"]) or [], day
            )
            out[item_id] = projections.evaluate_item(state, item, day, daily)[
                "date_limit"
            ]
        return out

    def _shown(self) -> dict[str, float | None]:
        """The state of the odometer sensor of each car, in the unit of the home."""
        out: dict[str, float | None] = {}
        for car_id, entity_id in self._entity_ids().items():
            state = self._hass.states.get(entity_id) if entity_id else None
            try:
                out[car_id] = float(state.state) if state else None
            except ValueError:
                out[car_id] = None
        return out

    def _overdue(self) -> set[str]:
        """The ids of the jobs that are due by their distance or their time."""
        state = self._store.state
        day = dt_util.now().date().isoformat()
        return {
            item_id
            for item_id, item in state["items"].items()
            if item["car_id"] in state["cars"]
            and projections.evaluate_item(state, item, day, None)["status"]
            == schedule.OVERDUE
        }

    # ── Steps ────────────────────────────────────────────────────────────────

    async def _apply(
        self,
        plan: dict[str, list[dict[str, Any]]],
        do: Callable[[str, dict[str, Any]], Awaitable[None]],
        *,
        is_asset: bool,
    ) -> None:
        """Run each step of *plan*. A step that fails does not stop the others."""
        broken: set[tuple[str, str]] = set()
        for kind, steps in plan.items():
            for step in steps:
                task_id = str(step.get("task_id"))
                text = self._text(is_asset, kind, step)
                needs = task_plan.NEEDS.get(kind)
                if text in self._failed or (needs and (needs, task_id) in broken):
                    broken.add((kind, task_id))
                    continue
                try:
                    await do(kind, step)
                except FAILURES as err:
                    broken.add((kind, task_id))
                    self._fail(text, err)
                    if kind in task_plan.REPLAY_STEPS:
                        self._stuck.add(task_id)

    async def _asset_step(self, kind: str, step: dict[str, Any]) -> None:
        match kind:
            case "adds":
                await self._call("add_asset", step["fields"])
            case "binds":
                await self._write(
                    self._store.set_bookkeeping,
                    "cars",
                    step["car_id"],
                    hk_asset_id=step["asset_id"],
                )
            case "updates":
                asset = {"asset_id": step["asset_id"]}
                fields = dict(step["fields"])
                if "name" in fields:
                    await self._call(
                        "update_managed_asset", {**asset, "name": fields.pop("name")}
                    )
                if fields:
                    await self._call("update_asset", {**asset, **fields})
            case "releases":
                await self._call(
                    "update_asset", {"asset_id": step["asset_id"], "managed_by": None}
                )

    async def _task_step(self, kind: str, step: dict[str, Any]) -> None:
        store = self._store
        match kind:
            case "deletes":
                await self._call(
                    "delete_task", {"task_id": step["task_id"], "force": True}
                )
            case "unlinks":
                await self._write(store.unlink_task, step["item_id"])
            case "forgets":
                await self._write(
                    store.forget_task, step["item_id"], origin=HOME_KEEPER_ORIGIN
                )
            case "adds":
                reply = await self._call("add_task", step["fields"], response=True)
                await self._link_task(step["item_id"], reply["task_id"])
            case "binds":
                await self._link_task(step["item_id"], step["task_id"])
            case "updates" | "arms":
                await self._call(
                    "update_task", {"task_id": step["task_id"], **step["fields"]}
                )
            case "records":
                await self._hold(step, step["completion"])
            case "edits":
                await self._edit(step)
            case "unseeds":
                await self._call("delete_completion", {**step, "origin": ORIGIN})
            case "clears" | "consumables":
                await self._call("set_task_consumable", step)
            case "replays" | "completes":
                fields = step["fields"]
                await self._call("complete_task", {**fields, "origin": ORIGIN})
                await self._hold(
                    step, {"task_id": step["task_id"], "ts": fields["completed_at"]}
                )
            case "meters":
                await self._call("set_task_meter", step)

    async def _link_task(self, item_id: str, task_id: str) -> None:
        await self._write(
            self._store.set_bookkeeping, "items", item_id, hk_task_id=task_id
        )

    async def _hold(self, step: dict[str, Any], completion: dict[str, Any]) -> None:
        """Write the completion of a step to its service. A start has no service."""
        if step["service_id"] is not None:
            guess = step.get("guess")
            await self._write(
                self._store.set_completion,
                step["service_id"],
                step["item_id"],
                completion if guess is None else {**completion, "guess": guess},
                seen=step["seen"],
            )

    async def _edit(self, step: dict[str, Any]) -> None:
        """Move a completion, change its fields, and write its time to the service."""
        task_id, ts = step["task_id"], step["ts"]
        new = step["move_to"]
        own = {(task_id, task_plan.instant(t)) for t in (ts, new) if t}
        self._own |= own
        try:
            if new:
                await self._call(
                    "move_completion",
                    {"task_id": task_id, "old_ts": ts, "new_completed_at": new},
                )
                ts = new
                # If the next call fails, the service still knows its completion.
                await self._hold(step, {"task_id": task_id, "ts": ts, "edit": True})
            if step["fields"] is not None:
                await self._call(
                    "update_completion",
                    {"task_id": task_id, "ts": ts, **step["fields"]},
                )
        finally:
            self._own -= own
        await self._hold(step, {"task_id": task_id, "ts": ts})

    async def _write(self, method: Any, *args: Any, **kwargs: Any) -> Any:
        """Run a store write of the sync. Its change does not ask for a new round."""
        self._writing = True
        try:
            return await method(*args, **kwargs)
        finally:
            self._writing = False
            await asyncio.sleep(0)

    async def _drain(self) -> None:
        """Send the queued undos and stock moves.

        An entry that Home Keeper refused is dropped. Another error keeps it for the
        next pass.
        """
        queue = self._store.state["sync"]
        for entry in list(queue["undo"]):
            await self._send(
                "undo",
                entry,
                "delete_completion",
                {"task_id": entry["task_id"], "ts": entry["ts"], "origin": ORIGIN},
            )
        for entry in list(queue["stock"]):
            await self._send("stock", entry, "adjust_part_stock", dict(entry))

    async def _send(
        self, kind: str, entry: dict[str, Any], service: str, data: dict[str, Any]
    ) -> None:
        try:
            await self._call(service, data)
        except (ServiceValidationError, vol.Invalid) as err:
            # The task or the part is gone. A second try fails the same way.
            _LOGGER.info("Home Keeper refused %s %s: %s", service, data, err)
        except TimeoutError as err:
            self._fail(f"{kind} {data}", err)
            if kind not in DONE_AFTER_TIMEOUT:
                return
        except FAILURES as err:
            self._fail(f"{kind} {data}", err)
            return
        await self._write(self._store.sync_done, kind, entry)

    # ── Home Keeper events ───────────────────────────────────────────────────

    def _is_own(self, event: Event[Any], ts: Any) -> bool:
        """Whether the event is of a change of this sync, or of no Car Keeper task."""
        key = (str(event.data.get("task_id")), task_plan.instant(ts))
        return (
            event.data.get("origin") == ORIGIN
            or _item_id(dict(event.data)) is None
            or key in self._own
        )

    def _background(self, job: Coroutine[Any, Any, None], name: str) -> None:
        self._entry.async_create_background_task(
            self._hass, job, f"car_keeper home keeper {name}"
        )

    @callback
    def _task_completed(self, event: Event[Any]) -> None:
        data = dict(event.data)
        if self._is_own(event, data.get("completed_at")):
            return
        item = self._store.state["items"].get(_item_id(data))
        if item is None:
            return
        task_id = str(data.get("task_id"))
        completion = {"task_id": task_id, "ts": str(data.get("completed_at"))}
        undone = self._undone.get(task_id)
        if undone:
            # A move sends its undo immediately before this event.
            held = task_plan.holder(self._store.state, task_id, undone.pop())
            if held is not None:
                service, item_id = held
                self._background(
                    self._change_service(service["id"], item_id, data), "move"
                )
                return
        self._background(
            self._log_from_home_keeper(item, data, completion), "completion"
        )

    async def _change_service(
        self,
        service_id: str,
        item_id: str,
        data: dict[str, Any],
    ) -> None:
        """Give a service the changes of its completion in Home Keeper."""
        state = self._store.state
        service = state["services"].get(service_id)
        if service is None or item_id not in state["items"]:
            return
        changes = task_plan.service_changes(
            state, service, item_id, data, dt_util.get_default_time_zone()
        )
        try:
            await self._store.update_service(
                service_id,
                changes,
                origin=HOME_KEEPER_ORIGIN,
                hk_completions={
                    item_id: task_plan.changed_completion(
                        service, state["items"][item_id], data
                    )
                },
            )
        except (HomeAssistantError, CarKeeperError) as err:
            _LOGGER.warning("Car Keeper did not change a service: %r", err)

    async def _log_from_home_keeper(
        self, item: dict[str, Any], data: dict[str, Any], completion: dict[str, str]
    ) -> None:
        if task_plan.holder(self._store.state, completion["task_id"], completion["ts"]):
            return
        try:
            await self._store.log_service(
                item["car_id"],
                task_plan.service_from_completion(
                    data, item, dt_util.get_default_time_zone()
                ),
                origin=HOME_KEEPER_ORIGIN,
                hk_completions={item["id"]: completion},
            )
        except (HomeAssistantError, CarKeeperError) as err:
            _LOGGER.warning("Car Keeper did not log a Home Keeper completion: %r", err)

    @callback
    def _task_uncompleted(self, event: Event[Any]) -> None:
        ts = str(event.data.get("ts"))
        if self._is_own(event, ts):
            return
        task_id = str(event.data.get("task_id"))
        self._undone.setdefault(task_id, []).append(ts)
        self._background(self._undo(task_id, ts), "undo")

    async def _undo(self, task_id: str, ts: str) -> None:
        """Take the job off its service, if the undo is not the first half of a move."""
        # Home Keeper sends the 2 events of a move with no wait between them.
        await asyncio.sleep(0)
        undone = self._undone.get(task_id) or []
        if ts in undone:
            undone.remove(ts)
            if not undone:
                del self._undone[task_id]
            await self._store.remove_completion(task_id, ts)

    @callback
    def _completion_updated(self, event: Event[Any]) -> None:
        if not self._is_own(event, event.data.get("ts")):
            self._background(
                self._completion_edited(
                    str(event.data.get("task_id")), str(event.data.get("ts"))
                ),
                "edit",
            )

    async def _completion_edited(self, task_id: str, ts: str) -> None:
        """A user changed the fields of a completion. The event does not have them."""
        held = task_plan.holder(self._store.state, task_id, ts)
        if held is None:
            return
        try:
            tasks = (await self._call("list_tasks", {}, response=True))["tasks"]
        except FAILURES as err:
            _LOGGER.warning("Car Keeper did not read a changed completion: %r", err)
            return
        entry = next(
            (
                c
                for t in tasks
                if t["id"] == task_id
                for c in t.get("completions") or []
                if c.get("ts") == ts
            ),
            None,
        )
        if entry is not None:
            service, item_id = held
            await self._change_service(
                service["id"],
                item_id,
                {**entry, "task_id": task_id, "completed_at": ts},
            )

    @callback
    def _task_deleted(self, event: Event[Any]) -> None:
        if _item_id(dict(event.data)) is not None:
            self.schedule()


async def async_release(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Give the appliances of Car Keeper to the user when Car Keeper is removed.

    The tasks are not touched: Home Keeper lifts their protection when the config
    entry is gone, so the user can delete them.
    """
    if not hass.services.has_service(HOME_KEEPER_DOMAIN, "list_assets"):
        return
    reply: Any = await hass.services.async_call(
        HOME_KEEPER_DOMAIN, "list_assets", {}, blocking=True, return_response=True
    )
    for asset in (reply or {}).get("assets", []):
        owner = asset.get("managed_by") or {}
        if owner.get("config_entry_id") == entry.entry_id:
            await hass.services.async_call(
                HOME_KEEPER_DOMAIN,
                "update_asset",
                {"asset_id": asset["id"], "managed_by": None},
                blocking=True,
            )
