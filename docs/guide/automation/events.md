# Events

Each change fires a `car_keeper_<noun>_<verb>` event on the Home Assistant bus.

| Event | When it fires |
|---|---|
| `car_keeper_car_added`, `_updated`, `_removed` | A car changes. |
| `car_keeper_odometer_updated` | A reading is stored. |
| `car_keeper_item_added`, `_updated`, `_removed` | A job changes. |
| `car_keeper_item_due_soon` | A job enters its warning window. |
| `car_keeper_item_overdue` | A job reaches a limit. |
| `car_keeper_service_logged`, `_updated`, `_removed` | A service record changes. |
| `car_keeper_settings_updated` | A setting changes. |
| `car_keeper_data_imported` | An import is written. |

The event is the same for each source of the change:

- the Cars tab
- a card
- a service
- a Home Keeper task

The event of a car, a reading, a job or a service record has `car_id`. Use it to filter on
1 car.

## Example automation

This automation sends a notification when a job of a car enters its warning window.

```yaml
automation:
  - alias: Car job due soon
    triggers:
      - trigger: event
        event_type: car_keeper_item_due_soon
    actions:
      - action: notify.notify
        data:
          title: "{{ trigger.event.data.car_name }}"
          message: >-
            {% set job = trigger.event.data %}
            {{ job.name }} is due soon.
            {% if job.distance_left is not none %}{{ job.distance_left }} {{ job.unit }} left.{% endif %}
            {% if job.days_left is not none %}{{ job.days_left }} days left.{% endif %}
```

A job with only a time has no `distance_left`, and a job with only a distance has no
`days_left`. The value is then empty, so the example checks each one.

## Payloads

The keys of each payload and more examples are in the
[events reference](https://github.com/prestomation/ha-car-keeper/blob/main/docs/EVENTS.md).
