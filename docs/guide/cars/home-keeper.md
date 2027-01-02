# Home Keeper tasks and parts

Car Keeper does not send its own reminders. Home Keeper does: the to-do list, the
calendar and the notifications.

## Appliances and tasks

Each car is an appliance in Home Keeper. Each job with **Make a Home Keeper task** is a
task on that appliance.

| Job | Home Keeper task |
|---|---|
| With a distance | A usage task on the odometer sensor of the car. A time interval is its backstop. |
| With a time only | A task that repeats after the interval. |
| A date job | A task with the due date. |

The appliance has the name and the area of the car, with its make and model. It never has
the VIN or the plate.

## Both ways

A service in Car Keeper marks the task done in Home Keeper. A task done in Home Keeper
logs a service in Car Keeper, with its date and reading. An undo in Home Keeper takes the
job off its service. A change of the date, the reading, the cost or the note goes to the
other side too.

For a job that nobody did yet, Home Keeper counts the time from the day that it got the task.
A task with only a time interval shows a first completion on the start date of the job. You can
move it to the date of your last service, and the job follows.

You can also select another due date for a task in Home Keeper. Car Keeper keeps that date until
you change the interval of the job.

A job that is off, or that has no interval, also turns its task in Home Keeper off. The task
keeps its history.

If you delete the task in Home Keeper, the job stays in Car Keeper with no task.

## Edit the job of a task

Car Keeper owns the name, the interval and the parts of each of its tasks. If you change 1
of them on the task in Home Keeper, the next sync writes the value of Car Keeper back. Edit
the job on the page of the car instead. Set the parts there too, or with the `parts` field of
`car_keeper.update_item`.

## Parts and stock

Add the parts of a car to its appliance in Home Keeper, such as an oil filter. Then select
the part in the [form of the job](jobs.md#the-parts-of-a-job), or use the `parts` field of
`car_keeper.update_item`. Home Keeper takes the part off the stock when the job is done. A service that you logged before the job had a task
takes no parts.

A Home Keeper task takes at most 20 different parts. Car Keeper sends the first 20. If Home
Keeper refuses the parts of a job, the services of that job wait for 1 to 2 hours. Then they go
to Home Keeper without the new parts, and the Home Assistant log has a warning. Correct the
stock of these parts in Home Keeper.

A service can also use more parts. The `parts_used` field of `car_keeper.log_service`
takes them off the stock.

## Remove Car Keeper

When you remove Car Keeper, the appliances stay in Home Keeper with their parts and
stock.
