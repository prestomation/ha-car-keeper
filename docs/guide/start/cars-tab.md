# The Cars tab

Car Keeper adds a **Cars** tab to the Home Keeper panel. Admins manage the cars, the jobs
and the settings in this tab. Home Keeper shows the tabs of its companions only to an
admin, so a user who is not an admin opens the Home Keeper panel with no **Cars** tab.
Every user can use the [dashboard cards](../views/cards.md).

## Open the tab

1. In the sidebar, select **Home Keeper**.
2. Select the **Cars** tab.

If Home Keeper is not installed or is too old, the tab is not there. A repair issue then
gives the cause. Read [Repair issues](installation.md#repair-issues).

## Pages of the tab

| Page | What you do there | Guide page |
|---|---|---|
| Garage | See each car and its status. Add a car. | [Garage and cars](../cars/garage.md) |
| Page of a car | Type or correct a reading. Manage the jobs. Log a service. | [Jobs and service log](../cars/jobs.md) |
| Add car | Add a car with its odometer and its starter jobs. | [Garage and cars](../cars/garage.md#add-a-car) |
| Settings | Set the unit of a new car and the starter jobs. | [Settings](../views/settings.md) |

## Links to a page

Each page of the tab has its own URL under `/home-keeper/cars`. Use the URL in a
bookmark or in a link on a dashboard.

| Page | Path |
|---|---|
| Garage | `/home-keeper/cars` |
| Page of a car | `/home-keeper/cars/car/<car id>` |
| Log service dialog of a car | `/home-keeper/cars/car/<car id>/log` |
| Add car | `/home-keeper/cars/add` |
| Settings | `/home-keeper/cars/settings` |

The **Back** button of the browser moves back inside the tab. A link to a deleted car
shows the notice **This car is gone**.

## Text that you did not save

An open form keeps your text when the data of the car changes, such as a new value of the
odometer sensor. The form also keeps your text when a save fails, and shows the error. The
text goes away when you select **Cancel** or open another page.

## Keyboard

In the **Log service** dialog, the Tab key stays in the dialog and the Escape key cancels
it. The same keys work in each question before a delete.

## On a phone

The tab works on a phone in the Home Assistant app.

<img src="../../images/garage-mobile.png" alt="The garage on a phone" width="300">
<img src="../../images/car-detail-mobile.png" alt="The page of a car on a phone" width="300">
