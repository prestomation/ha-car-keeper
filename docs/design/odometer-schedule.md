---
title: Odometer and due rule
summary: The odometer transitions, the units, the rule that decides when a job is due, the service history and the starter jobs, with their state machine tests.
implements:
  - custom_components/car_keeper/units.py
  - custom_components/car_keeper/readings.py
  - custom_components/car_keeper/schedule.py
  - custom_components/car_keeper/history.py
  - custom_components/car_keeper/templates.py
  - custom_components/car_keeper/odometer.py
related: [data-model, entities, frontend]
source_hash: b26bdec1e092
---

# Odometer and due rule

These are the rules of Car Keeper. Each is a pure function that takes plain values and the
date of today, so the unit tier and the mutation gate check it with no Home Assistant.

## Goals

- **G1. Distance or time, whichever comes first.** A job is due at the first of its limits.
- **G2. An odometer that does not lie.** A reading never goes down without an admin
  correction, and each reading says where it came from.
- **G3. Works with no sensor.** A typed odometer has every feature.
- **G4. The server decides what is due.** Only the units have a TypeScript copy, and a
  golden corpus holds the 2 copies together.
- **G5. State machines are tested as state machines.** Each one has a Hypothesis model test.

## Non-goals

- The schedule of a car maker. The starter jobs are common intervals that the user edits.
- A reading for each trip. A sensor keeps at most 1 reading a day.

## Design

### Units

`units.convert` converts between km, miles and meters. The rounding is half up with the
same float operations as `units.ts`: a reading to 1 decimal, an interval to a whole unit, a
starter interval to 100. `units.group_digits` writes `15,000`.

### The odometer

The odometer of a car is `{source, entity_id, value, updated, offset, lower}`. Each
transition of `readings.py` returns the next odometer and the reading to store.

| Transition | Rule |
|---|---|
| `readings.typed` | A value below the last one fails with `odometer_decreased`, and one above `MAX_READING` with `invalid_reading`. |
| `readings.from_entity` | Converts the sensor unit to the car unit and adds the offset. A value that is not a number, or above `MAX_READING`, changes nothing. 1 lower value is noise. A second lower value in a row asks for a repair issue. |
| `readings.corrected` | An admin sets any value, the offset for a new instrument cluster, or both. An offset alone makes no reading. |
| `readings.bound` | Changes the source. The value and the readings stay. |

`readings.add` keeps the readings in time order, with at most 1 sensor reading a day.

`readings.follow_service` keeps the reading of a service equal to its service. After an edit or
a delete, the old reading goes away, and the new one comes in at the time of the log. A later
service that the old reading hid gets its own reading. Each one must be above the reading before
it and not above the one after it. `readings.last_reading` then gives the odometer: the last
reading that is left, or no value. A newer reading stays the odometer. An import that brings a
service back hides the lower reading again (`readings.without_hidden`).
`document._follow_odometer` then corrects the copies: a reading that Car Keeper filled in, and the
start of a job with no service. A bound sensor gives its value again.

`OdometerFollower` (`odometer.py`) copies the state of each bound sensor into the store, and
shows the repair issue `odometer_decreased_<car id>`. A correction deletes it. When the
entity registry renames a bound sensor, the car takes the new entity ID. An hourly check
writes `gone_since` for a sensor with no number. After 3 days of that (`readings.is_gone`),
it shows `odometer_gone_<car id>` until a number comes.

### The due rule

`schedule.evaluate` returns `status`, `first`, `distance_limit`, `distance_left`,
`date_limit`, `days_left` and `eta_days` for 1 item.

- The base is `last_done`, else `start`. A `start` that is a real service (`done`) wins when
  it is later (`schedule.counts_from`). The distance limit is the base reading plus
  `interval_distance`. The date limit is the base date plus `interval_months`.
  Each stored date is in the years 1900 to 2999 (`models.date_field`), so no step of the
  sync goes past the calendar of Python.
- A date item is due at `due_date`. A service near or after it moves it to the next due
  date of `interval_months`. Without an interval, the job is done for good
  (`schedule.date_due`).
- A limit is `overdue` at or past it, `soon` inside the warning window, else `ok`. The
  warning window is the value of the item. Else it is the value of the car, at most a
  quarter of the interval, so a job of each month is not always soon (`projections.lead`).
  The full window says if a service counts for a due date (`schedule.date_due`).
- The rule divides the distance left by the daily distance to compare it with a date. The
  limit with fewer days is `first`. With no daily distance, the date limit is first.
- `schedule.daily_distance` is the average of the readings of the last 90 days, with a span
  of 7 days or more.
- `schedule.sort_key` orders the jobs of a car: the worst status, then the nearest limit.
  `item_ids` of the car summary is this order, with the jobs with no limit and the jobs that
  are off last. The tab and the cards use it, so the next job is the first row.

### The service history

A service record can do many jobs. `history.last_done` is the latest service that did a
job: the latest date, then the highest reading, then the latest time of logging. An older
service goes in the history and does not move `last_done` back. `history.stock_moves`
gives the change of each part count between 2 versions of a service, so a delete gives the
parts back.

A service of today with no reading takes the odometer, with the mark `reading_filled`. A change
of its date removes such a reading. An older one stays as the user typed it, and its job counts
from the best known reading of that date (`history.reading_at`): the last one on or before it.
The car had that distance or more, so the job comes too early, never too late. With no earlier
reading, the job has only its time limit, because a later reading makes it too late. A
correction to a lower value removes the higher readings before it. Each new reading, service or
start computes `last_done` of all jobs of the car again.

### Starter jobs

`templates.TEMPLATES` holds 16 common jobs with the fuel types that need them, a distance in
km and a number of months. Registration, insurance and inspection are date jobs. The
inspection repeats every 12 months, the shortest common rule; the tab says that the country
and the age of the car decide it (24 months for the German HU). A car with
a timing chain leaves the timing belt out. The `templates` setting changes an interval or
turns a job off. `templates.items_for` converts the distance to the unit of the car and
rounds it to 100. It makes a date job only with a date from the user: a date of today makes a
new car overdue the day after. `templates.left_out` names the date jobs with no date.

### Tests

| State machine | Test | Invariants |
|---|---|---|
| Odometer | `tests/unit/test_odometer_stateful.py` | The value goes down only by a correction. It is the last reading. 1 sensor reading a day. The issue comes from the second lower value. |
| Job status | `tests/unit/test_status_stateful.py` | Limits, status and first match a model through drives, a job done, edits, jumps and unit changes. |
| Service visits | `tests/unit/test_history_stateful.py` | `last_done` is the latest service. The stock moves add up to the parts in use. |

`tests/fixtures/shared/registry.json` lists the shared rules. The Python tests write the
corpus, and `shared-corpus.test.js` replays it against `units.ts`.

## Trade-offs

- **A repair issue after 2 lower values** over **a refusal of each lower value**: a cloud
  that reports an old value 1 time makes no noise, and a new instrument cluster is found.
- **A status only from the server** over **a copy of the due rule in the frontend**: the tab
  shows new limits after a save, and the rule is in 1 place.

## One-way doors

- The starter job ids, which items keep in `template_id`.
- The repair issue ids `odometer_decreased_<car id>` and `odometer_gone_<car id>`.
