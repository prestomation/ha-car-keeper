# Jobs and service log

A job is a maintenance item of a car, such as an oil change. Its interval is a distance,
a time or both. It is due at the limit that comes first.

## When a job is due

Each job counts from the last service that did it. With no service yet, it counts from
the date and the reading that you give, else from today and the odometer of today.

A date job, such as the registration, is due at a date. A service near the date moves the
job to the next year.

## The warning window

Car Keeper warns you before a limit. The warning window of a car starts at 1,000 km (600
miles) and 30 days. To change it:

1. Open the form of the car or of a job with **Edit**.
2. Select **Advanced**.
3. Type the distance, the days or both, then select **Save**.

The warning window of a job replaces the one of its car. An empty field on a job uses the
value of the car. For a short interval, the window of the car is at most a quarter of the
interval. A window that you set on the job stays as it is.

## Add or edit a job

On the page of a car, select **Add job**, or **Edit** on a job. Give a name and an
interval. For a job that is due at a date, select **Due date** in **Limit** and give the
date. To correct a date later, edit the job. **Make a Home Keeper task** puts the job in Home Keeper with its reminders.
Clear **On** to keep a job with no reminders.

![The form of a date job with the advanced fields](../../images/edit-job-desktop.png)

### The parts of a job

**Parts** shows the consumables of the car in Home Keeper, with their stock. Select a part, such
as an oil filter, and give the amount for 1 service. Home Keeper then takes it from the stock
each time the job is done. This needs **Make a Home Keeper task**.

The list shows only when the appliance of the car has consumables. To add one, open the
appliance with **Open in Home Keeper**. Read
[Parts and stock](home-keeper.md#parts-and-stock) for the details.

![The parts in the form of a job](../../images/job-parts-desktop.png)

## Log a service

Select **Done** on a job. The dialog selects that job. Select the other jobs of the same
visit, and give the date, the reading, the cost and the shop.

With no reading, a service of today takes the odometer. For an earlier date, the job counts
from the last reading that Car Keeper knows for that date. If there is no reading for that
date or before it, give one. Without it, the job has no distance limit.

![The Log service dialog](../../images/log-service-desktop.png)

Every Home Assistant user can log a service. The to-do list of a car also logs a
service when a user checks a job.

## Service history

The service history shows each service of the car, the newest first, with the total cost.

To correct a service, select **Edit** on it. Change the jobs, the date, the reading, the cost,
the shop or the notes, then select **Save**. Car Keeper changes only what you typed. The
completion in Home Keeper gets the same change.

A service with no typed reading has the odometer of its day. A new date empties that field.
Type the reading of the new date there.

![The form of a past service](../../images/edit-service-desktop.png)

Only an admin can change or delete a service. Before a delete, there is a question.

A delete also removes the Home Keeper completion. The parts go back to the stock.
