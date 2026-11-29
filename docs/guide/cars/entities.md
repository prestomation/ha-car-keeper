# Car entities

Car Keeper adds 1 Home Assistant device for each car. The entities of the car are on that
device. Use them on a dashboard, in an automation or in a voice assistant.

## Entities of a car

| Entity | Name | State |
|---|---|---|
| `sensor` | Odometer | The reading, in the unit of the car. |
| `sensor` | Next due distance | The distance to the nearest distance limit. |
| `sensor` | Next due date | The nearest date limit. |
| `sensor` | Maintenance status | `ok`, `soon` or `overdue`. |
| `binary_sensor` | Maintenance overdue | On when a job of the car is overdue. |
| `todo` | Maintenance jobs | The count of the jobs that are due soon or overdue. |

Each entity keeps its entity id when you rename the car. When you delete a car, Car Keeper
removes its device and its entities.

## Attributes

The attributes give the job behind each state. Every user can read them.

| Entity | Attributes |
|---|---|
| Odometer | `reading`, `unit`, `source`, `updated` |
| Next due distance | `item_id`, `job`, `distance_limit`, `status` |
| Next due date | `item_id`, `job`, `days_left`, `status` |
| Maintenance status | `next_item_id`, `next_job`, `due_count`, `due_jobs`, `daily_distance` |
| Maintenance overdue | `overdue_jobs` |

`daily_distance` is the average distance for each day over the last 90 days. Car Keeper
uses it to compare a distance limit with a date limit.

## To-do list

The **Maintenance jobs** list of a car shows each job that is due soon or overdue. Check a
job on the list to log a service for that job, with the date of today and the odometer
reading of now. The list accepts only a check of a job.

## Example automation

This automation sends a notification when a car has an overdue job.

```yaml
automation:
  - alias: Car maintenance overdue
    triggers:
      - trigger: state
        entity_id: binary_sensor.civic_maintenance_overdue
        to: "on"
    actions:
      - action: notify.notify
        data:
          message: "The Civic has an overdue job."
```

For a trigger on each job, use the events. Read [Events](../automation/events.md).
