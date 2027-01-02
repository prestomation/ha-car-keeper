# Dashboard cards

Car Keeper has 2 cards for a dashboard. Every Home Assistant user can use them.

![The garage card and the car card](../../images/cards-desktop.png)

## Garage card

The garage card shows each car with its odometer, its status and its next job.

```yaml
type: custom:car-keeper-garage-card
title: Our cars
```

## Car card

The car card shows 1 car with its jobs. A user can type a reading and mark a job done
there. The card has no other control.

After you tap **Done**, a message shows the name of the job with **Undo** for 10 seconds. **Undo**
deletes the new service record. The job gets its old status back, and its parts go back to the
stock in Home Keeper. Every user can use it.

![The message with Undo after a tap on Done](../../images/undo-done-desktop.png)

```yaml
type: custom:car-keeper-car-card
car_id: 0a1b2c3d4e5f
max_height: 320
```

Find the `car_id` in the address of the page of the car: `/home-keeper/cars/car/<car_id>`.

## When a card has no data

A card shows **Loading** until the first data arrives, or the error when Car Keeper does not
answer. A card that had data keeps it
below the error. The error goes away with the next good answer.

## Options

| Option | Card | Meaning |
|---|---|---|
| `title` | Both | The title. The default is "Garage", or the name of the car. |
| `car_id` | Car card | The car to show. |
| `max_height` | Both | A height in pixels. Above it, the list scrolls inside the card. With no `max_height`, the card grows with its content. |
| `min_height` | Both | A height in pixels. The card is at least this tall. It cannot be above `max_height`. |
