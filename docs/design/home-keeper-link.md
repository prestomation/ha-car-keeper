---
title: Home Keeper link
summary: How Car Keeper checks Home Keeper, adds the Cars tab, and keeps an appliance for each car and a task for each job in Home Keeper.
implements:
  - custom_components/car_keeper/home_keeper.py
  - custom_components/car_keeper/task_plan.py
  - custom_components/car_keeper/sync_steps.py
  - custom_components/car_keeper/hk_sync.py
related: [architecture, data-model, frontend]
source_hash: 2399c778797e
---

# Home Keeper link

Car Keeper owns the cars, the jobs and the service history. Home Keeper owns the reminders: the
to-do list, the calendar, the notifications, the parts stock and the device page. Car Keeper uses
only the Home Keeper services, its events and the Python API of the panel tab.

## Goals

- **G1. Say why.** If Home Keeper is missing, not set up or too old, the config flow stops
  with that reason, and a running Car Keeper shows a repair issue with the same reason.
- **G2. Never block setup.** Car Keeper never raises `ConfigEntryNotReady` for Home Keeper.
- **G3. Follow Home Keeper.** When Home Keeper loads, reloads or goes away, the tab, the
  issue and the sync follow with no restart.
- **G4. 1 task for each job.** A job with `add_task` has at most 1 Home Keeper task.
- **G5. Both ways, no loops.** A service in Car Keeper completes the task. A completion
  in Home Keeper logs a service. A change never comes back as a loop.
- **G6. No change to Home Keeper.** The sync uses only what Home Keeper 0.35.0 has.

## Non-goals

- A Home Keeper version range. Each version from the minimum on is supported.
- Reminders of Car Keeper's own, and a copy of the parts stock.
- Rules on live readings, such as a tire pressure ([IDEAS.md](../../IDEAS.md)).

## Design

### The check and the tab

`home_keeper.async_check` returns `home_keeper_missing`, `home_keeper_not_set_up`,
`home_keeper_too_old` or None. Too old is a version below `const.HOME_KEEPER_MIN_VERSION`
(`0.35.0`), or no `panel_tabs` module. 0.35.0 is the first version with managed appliances, the
panel tab API, the companion export and the `parts` list of `set_task_consumable`.

`HomeKeeperLink` runs the check at setup, on each change of a Home Keeper config entry and when
the component loads. On a pass it registers the tab (id `cars`, element `home-keeper-cars-tab`,
host API 1) and calls `register_companion`. On a failure it removes the tab and shows the repair
issue of the reason. Home Keeper reloads its entry for some of its own changes. So when its entry
stops, the sync stops at once, but the tab and the issue wait for `RELOAD_GRACE_S`. When it is
available again, the sync runs. A stop removes the tab and the issue.

### The plan

`task_plan.py` is pure. It compares the document with `list_assets` and `list_tasks`.

| Car Keeper | Home Keeper |
|---|---|
| A car with a device | 1 managed appliance with the name, the make, the model and the area. Never the VIN or the plate: `list_assets` is open to each user. |
| A job with a distance interval | A `sensor` task in `usage` mode on the attribute `reading` of the odometer sensor. `target` is the interval, `baseline` the reading of the base. A time interval is `also_every` with `combinator: any`. |
| A job with only a time interval | A `floating` task in months. |
| The start of a time job that nobody did | `last_completed` of the new task, because Home Keeper makes a floating task with no completion due at once. It fires no completed event. |
| A last service that the user gave (`start.done`) | 1 completion at noon of that day. |
| A job that is off | The same task with `enabled: false`. |
| A date job | A `one-off` task, due at the next due date. |
| The parts of a job | The part links of the task (`set_task_consumable`), as a list that Home Keeper takes: no part that is gone, each part 1 time, no quantity of 0, at most 20. |
| A job of a service | 1 completion with `origin: car_keeper`, the reading on a sensor task, and the cost on the first job of the service only. |

A Home Keeper record is Car Keeper's when `managed_by.integration` is `car_keeper`. An appliance
names its car in `managed_by.car_id`. A task names its job in `source.car_keeper.item_id`.
`task_plan.TASK_STEPS` is the order of the task steps. These rules of Home Keeper set it:

- **A completion takes the linked parts off the stock.** A service that was logged before its
  task was made is history. Its completion is a `replays` step, while the task has no links.
- **A completion ends a one-off task, and only another value of `due` arms it.** So `arms`
  comes last. A task that ended on its next date gets the day after it first.
- **A task that refuses a replay (`stuck`)** gets its links back, and its new completions go on.
- **`complete_task` with no reading takes the odometer of now.** An `edits` step takes it out.

**No step completes a job that nobody did.** Home Keeper counts the time limit of a usage task with
no completion from the day that the task was made. If the job is older, the limit is later by those
days. A floating task with no history gets its due date from `snooze_task` (`defers`), 1 time for
each interval and date of the job (`hk_due`). So a date that a user selects in Home Keeper stays.

`hk_task_id` with no task means that a user deleted the task, but only while the job wants one. For
a job that is off or has no limit (`wants_task`), the plan clears the link. Each completion of a
task has its own time. A service gets that time before the call, with the mark `open`. A move keeps
the old time in `was`. So a lost reply does no harm: the next pass finds the completion.

A task reads the attribute of the odometer sensor, because the state is in the unit of the home.
A task of 0.1.0b1 has none, and a change of the unit of a car leaves the old number in Home
Keeper. An `updates` step sends the binding with the baseline, converted for a job with no start
reading (`task_plan.old_baseline`). If a task is due only because of the other unit
(`task_plan.due_by_mistake`), 2 updates change its type to `use` and back, because Home Keeper
then clears the due date with no completion.

### The sync

`HomeKeeperSync` (`hk_sync.py`) runs a pass when Home Keeper becomes available, after each store
change, and when a device or an entity of Car Keeper is created. A pass sends the queue of the
store (`sync.undo`, `sync.stock`), then plans and runs the steps, and plans again until a plan is
empty. 1 pass runs at a time. A change during a pass makes 1 more pass. The pass yields to the
event loop after each call and each store write.

`sync_steps.py` is pure. It has the order of a pass (`StepLog`), the calls of each step, and the
meaning of each event (`Completions`). A step that fails stops only a step that needs it
(`sync_steps.NEEDS`): a new completion waits for the part links, because it takes the parts. After
`LINKS_WAIT` (1 hour) it goes with the links that the task has. The log has each failure 1 time,
but not the one of a reload (`HomeKeeperAway`). The next pass comes after 1 minute, and each failed
pass doubles that time, up to 1 hour. Each call has `CALL_TIMEOUT_S`. A refused entry of the queue
is dropped: its task or its part is gone. So is a stock move after a time limit, because the count
moves before Home Keeper saves.

| What occurs | What the sync does |
|---|---|
| A service is deleted, or a job is taken off it | `delete_completion` of the queued completion. |
| The parts of a service change | `adjust_part_stock` of each queued move. |
| A date, reading, cost, note, person or job of a service changes | The store marks its completions with `edit`. An `edits` step moves the completion, or sends all its fields, because Home Keeper clears a field that is not there. A photo, and a cost that a user gave to another job of the service, stay. |
| A completion in Home Keeper, with another origin | `log_service` with the date, the reading and the cost of the event, and origin `home_keeper`. |
| A completion is moved in Home Keeper | 1 `update_service`. Home Keeper sends an undo and a completion in 1 turn of the loop, and the sync takes the 2 as a pair. |
| A completion is edited in Home Keeper | 1 `update_service`, with the fields from `list_tasks`. A change of the service that waits wins. These events have no origin, so the sync remembers its own changes. |
| The completion for the start of a job is moved, edited or undone in Home Keeper | The `start` changes. No service is logged, and an undone one does not come back. |
| A completion is undone in Home Keeper | The job comes off its service. A service with no job left is deleted. |
| A task is deleted in Home Keeper | The job keeps its data, and `add_task` goes off. |
| A car is deleted, or Car Keeper is removed | The appliance is released (`managed_by: null`). The user keeps it with its stock. |

### Tests

`tests/unit/test_reconcile_stateful.py` runs the plan and `sync_steps.py` against a model of Home
Keeper (`tests/fakes/home_keeper_model.py`): changes on both sides, and calls that fail before or
after they work. A random walk in the component tier checks the same `sync_invariants.py` with
the real store and events. The Docker tier uses the real Home Keeper.

## Trade-offs

- **A usage task on Car Keeper's own odometer sensor** over **a triggered task**: Home Keeper
  shows the distance left with no new code, also for a typed reading.
- **Few locked fields** over **a lock on each field**: Home Keeper drops a locked field from each
  update, also from the owner. So a pass writes the other fields of the car again.
- **A late time limit** over **a completion that nobody did**: it starts automations.
- **No stock move for a service older than its task** over **a guess** if it was counted.
- **A pass that plans from both sides** over **1 call for each change**: a pass also repairs.

## One-way doors

- The tab id `cars`, the element `home-keeper-cars-tab` and the host API version 1.
- The repair issue ids, which match the abort reasons.
- `managed_by` with `integration`, `display_name`, `icon`, `config_entry_id`, `car_id`,
  `deletion_protected`, `locked_fields`. `source.car_keeper`: `car_id`, `item_id`, `device_id`.
- The origin `car_keeper` of a completion and a snooze, and the service origin `home_keeper`.
