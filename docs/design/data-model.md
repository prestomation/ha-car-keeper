---
title: Data model
summary: The storage document of Car Keeper, its records, the store that is its only write path, and the export and import.
implements:
  - custom_components/car_keeper/models.py
  - custom_components/car_keeper/records.py
  - custom_components/car_keeper/store.py
  - custom_components/car_keeper/import_export.py
related: [architecture, odometer-schedule, services-events]
source_hash: d95df8c7f591
---

# Data model

Car Keeper keeps 1 JSON document, `.storage/car_keeper`, which only `CarStore` changes.

## Goals

- **G1. One write path.** Each change goes through 1 store method. That method checks the
  input, saves, and fires the events.
- **G2. Pure rules.** The builders and the import plan take plain values and an explicit time.
- **G3. A load never fails.** A missing or damaged section loads as an empty section.
- **G4. One unit for one car.** Each number of a car is in the unit of that car.
- **G5. A round trip keeps the data.** An import of an export gives the same document.

## Non-goals

- A file for each car, or a migration step for a new section.
- More than 1 meter for a car, such as engine hours ([IDEAS.md](../../IDEAS.md)).

## Design

### Document

| Section | Holds |
|---|---|
| `cars` | The cars, by id |
| `items` | The maintenance jobs, by id |
| `services` | The service records, by id |
| `readings` | The odometer readings of each car, in time order |
| `settings` | `unit` (of a new car) and `templates` (the starter job overrides) |
| `sync` | The work that waits for Home Keeper: `undo` (`{task_id, ts}`) and `stock` (`{asset_id, part_id, delta}`) |

`models.normalize_state` runs on each load. It adds each missing section, and replaces a
value of the wrong type with the empty value. Storage minor version 2 runs
`models.migrate_ids` once: it changes the old fuel `petrol` and the old job ids `tyre_*` and
`gearbox_oil` to `gasoline`, `tire_*` and `transmission_oil`.

`records.repair` then checks each record, so a record that is not valid never stops a read. A
field with an error gets a safe value, and the good fields stay. A record with no car goes
away, because no surface can show it. The log names each repair, and the next save writes it.

### Settings

`settings.unit` is the only copy of the unit of a new car. With no storage file, it starts
from the unit system of Home Assistant (`CarStore.load`). The Cars tab and
`car_keeper.set_settings` change it.

### Records

| Record | Fields |
|---|---|
| Car | `name`, `make`, `model`, `year`, `trim`, `fuel`, `unit`, `vin`, `plate`, `engine_code`, `transmission_code`, `first_registered`, `area_id`, `notes`, `lead_distance`, `lead_days`, `odometer`, `photo`, `created`, `hk_asset_id` |
| Item | `car_id`, `name`, `kind` (`job` or `date`), `interval_distance`, `interval_months`, `due_date`, `lead_distance`, `lead_days`, `notes`, `enabled`, `add_task`, `parts`, `template_id`, `start`, `last_done`, `hk_task_id`, `notified` |
| Service record | `car_id`, `date`, `reading`, `items`, `shop`, `notes`, `who`, `cost`, `parts_used`, `logged`, `origin`, `hk_completions` |
| Reading | `ts`, `value`, `source` (`manual`, `entity`, `service`, `correction`), `by` |

- `models.build_car`, `models.build_item` and `models.build_service` check the input of a
  service and make the record. The update builders return the record and the names of the
  fields that changed.
- `records.check_car`, `records.check_item`, `records.check_service` and
  `records.check_reading` run the rules of these builders on a full record, and return each
  error. The import and the load use them.
- A new car gets the warning window of its unit: 1,000 km or 600 miles, and 30 days.
- A new item counts from `start`: today and the odometer of today, or the last date and
  reading that the admin gives.
- `last_done` is not input. It follows from the history (`history.refresh`).
- `parts` of an item and `parts_used` of a service are Home Keeper parts
  `{asset_id, part_id, quantity}` (`models.clean_parts`).
- `hk_asset_id`, `hk_task_id`, `notified` and `hk_completions` are bookkeeping of the syncs
  and of the due check. `hk_completions` maps a job to its Home Keeper completion
  `{task_id, ts}`.

### The store

- A store method changes `state`, then `_commit` saves, adds 1 to `revision`, fires the
  events and tells each listener. A failed listener is logged, and the next one still runs.
- An update that changes no field fires no event.
- `CarStore.log_service` with a reading above the odometer moves the odometer to it.
- `CarStore.update_car` with a new `unit` converts the odometer, the readings, the
  intervals, the warning distances and the service readings 1 time.
- `CarStore.delete_car` deletes the items, the service records and the readings of the car.
- `CarStore.delete_service`, and an `update_service` that takes a job off, queue the Home
  Keeper completion in `sync.undo`. A change of `parts_used` queues the moves of
  `history.stock_moves` in `sync.stock`. A change with origin `home_keeper` queues no undo.
- `CarStore.check_due` stores in `notified` the last due point that fired an event, so each
  `item_due_soon` and `item_overdue` fires 1 time for each due point.
- `store.now` and `store.today` are the only clocks.

### Export and import

`import_export.export_document` returns `{format, version, data, skipped}`. `NOT_EXPORTED`
names each stored field that the export leaves out, with the reason: the Home Keeper ids,
the photo, `notified` and `last_done`, which the history gives again. The `sync` queue is
not exported.

`import_export.plan_import` is an upsert. A car matches by id, then by VIN, then by name.
An item matches by id, then by its car and its name. It never deletes a record. A sensor
that the install does not have makes a typed odometer, with a warning.
`import_export.apply_plan` writes the plan and computes `last_done` again.

- **Merge.** A key that the document does not give stays, also in `odometer` and `start`. A
  null clears only a field that can be empty (`import_export.NULLABLE`).
- **Odometer.** The newest reading wins, by its time (`readings.is_newer`). With no time, the
  higher value wins. So an old export never takes the odometer back. `readings.merge` adds
  each reading that the car does not have, and the odometer follows a newer one.
- **Unit.** A stored car keeps its unit. Each distance of the document is converted to it.
- **Check.** Each record passes the checks of `records`. 1 error blocks the whole import, and
  the report has the path and the message of each error.
- **Old ids.** The ids of 0.1.0b1 change as in the storage migration.

A Hypothesis model test (`tests/unit/test_import_stateful.py`) imports old exports over a
document that changes. Property tests prove that no import writes a record that a load must
repair, and 3 fixed points: an import of an export into an empty document gives the document,
an import into the same document changes nothing, and an export of an import of an export is
the first export.

## Trade-offs

- **Values in the unit of the car** over **km in storage**: the user reads the numbers that
  they typed. The cost is 1 conversion pass when an admin changes the unit of a car.
- **`last_done` computed from the history** over **a field that the user sets**: a delete
  or an edit of a service record can never leave a wrong value.

## One-way doors

- The storage key `car_keeper`, the version `1.1`, the section names and the record fields.
- The `sync` entries `{task_id, ts}` and `{asset_id, part_id, delta}`, and the value
  `{task_id, ts}` of `hk_completions`.
- The values of `fuel`, `kind` and the reading `source`.
- The export `format` 1 and the keys of `data`.
