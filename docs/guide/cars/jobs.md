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
Only an admin can delete a service. Car Keeper asks first. The delete also removes the
Home Keeper completion, and the parts go back to the stock.

If the reading of that service was the [odometer](odometer.md), the odometer goes back to the
reading before it.
