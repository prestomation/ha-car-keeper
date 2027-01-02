# Services

Each Car Keeper data action is a `car_keeper.*` service, so an automation or a script can do
what the Cars tab does. A voice assistant has no Car Keeper command of its own. To use a
service by voice, call it from a script and expose the script to the assistant.

## Services

| Service | Who can call it | What it does |
|---|---|---|
| `car_keeper.add_car` | Admins | Adds a car, with its odometer and the starter jobs. |
| `car_keeper.update_car` | Admins | Changes a car. A new unit converts each value of the car. |
| `car_keeper.delete_car` | Admins | Deletes a car with its jobs and history. |
| `car_keeper.set_odometer` | Every user | Stores a reading. It cannot be below the last one. |
| `car_keeper.correct_odometer` | Admins | Stores any reading, and an offset for a new instrument cluster. |
| `car_keeper.add_item` | Admins | Adds a maintenance job. |
| `car_keeper.update_item` | Admins | Changes a job. |
| `car_keeper.delete_item` | Admins | Deletes a job. |
| `car_keeper.apply_templates` | Admins | Adds starter jobs to a car. |
| `car_keeper.log_service` | Every user | Adds a service record and marks its jobs done. |
| `car_keeper.update_service` | Admins | Changes a service record. |
| `car_keeper.delete_service` | Admins | Deletes a service record. |
| `car_keeper.set_settings` | Admins | Changes the unit of a new car and the starter jobs. |
| `car_keeper.export_data` | Admins | Returns all data for the Home Keeper export. |
| `car_keeper.import_data` | Admins | Adds and updates data from an export. |
| `car_keeper.list_cars` | Every user | Returns the cars with their status. |
| `car_keeper.get_car` | Every user | Returns 1 car with its jobs and history. |
| `car_keeper.list_items` | Every user | Returns the jobs with their limits. |
| `car_keeper.list_services` | Every user | Returns the service records. |

## Names and IDs

`car_id` takes the name or the ID of a car. `items` takes the names or the IDs of the jobs of
that car.

```yaml
action: car_keeper.log_service
data:
  car_id: Civic
  items: [Engine oil, Tire rotation]
  cost: 84.50
```

- Capital letters and spaces at the ends do not matter.
- If 2 cars have the same name, the call fails and nothing changes. The message gives the ID of
  each car. Use 1 of them.
- If you rename a car, change its name in your automations too. An ID always stays the same.
- `item_id` and `service_id` take only an ID. `car_keeper.get_car` returns the IDs.

## Starter date jobs

`car_keeper.add_car` and `car_keeper.apply_templates` take the date of each date job in
`due_dates`. A date job with no date is not added, and `left_out` in the reply has its id.

```yaml
action: car_keeper.add_car
data:
  name: Civic
  starter_jobs: [engine_oil, registration, insurance]
  due_dates:
    registration: "2027-03-01"
```

This call adds the oil change and the registration. The reply has
`left_out: [insurance]`.

## Starter job settings

`car_keeper.set_settings` changes only the starter jobs and the fields that you give in
`templates`. Use `null` for a starter job to get its built-in values again.

```yaml
action: car_keeper.set_settings
data:
  templates:
    engine_oil:
      km: 12000
    wipers: null
```

## More about the services

The full list of the services and their fields is in the
[API reference](https://prestomation.github.io/ha-car-keeper/developer/api).

Each change that a service makes fires an event. Read [Events](events.md).
