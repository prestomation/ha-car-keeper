# Changelog

All changes to this project that a user can see are in this file. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). `manifest.json` `version`
is the single source of truth (see `RELEASE.md`).

## [0.1.0b4]

### Fixed

- **Service logged again.** If you delete a service and log it again while Home Keeper is
  away, its Home Keeper task now keeps the new completion.
- **Second due events.** A change of the distance unit of a car no longer fires a second
  event for a job that is due soon or overdue.
- **Lower odometer repair.** The repair message about a sensor that reports lower values
  now goes away when you delete the car or change its odometer source.
- **Readings at the clock change.** Readings and services from the hour that comes 2 times
  in autumn are now in the right order. This also corrects the readings that you have.
- **Import of changed services.** When an import changes a service, Home Keeper now gets
  the change too.

## [0.1.0b3]

### Changed

- **Shorter default warning.** The warning window of a car is now at most a quarter of the
  interval of a job, so a monthly job is not always due soon. A window that you set on the
  job stays as it is.

### Fixed

- **Date job reminders.** A date job, such as the registration, gets its next reminder in
  Home Keeper after each service. A reminder that stopped comes back after the update.
- **Jobs turned off.** A job that you set off and on again keeps its Home Keeper task with
  its history. If such a job has no task now, select **Make a Home Keeper task** again.
- **Services without a reading.** A job keeps its distance limit when you log a service with
  no reading and the car has an older reading. Jobs that lost the limit get it back after the
  update.
- **Sync after an error.** 1 task that Home Keeper refuses no longer stops the sync for all
  cars. Car Keeper tries it again by itself.
- **Parts stock.** A new Home Keeper task no longer takes parts off the stock for services
  that you logged before. Check the stock of your parts, because Car Keeper cannot correct
  an old count.
- **Time limit of distance jobs.** A Home Keeper task with a distance and a time now counts
  the time from the last service, also when you logged it before the task was made.
- **Corrected services.** A new date, cost, reading or note of a service now goes to Home
  Keeper. A change in Home Keeper keeps the shop and the parts of the service.
- **Distance unit changes.** A job with no start reading keeps the right distance limit in
  Home Keeper when you change the unit of its car.
- **Home Keeper reloads.** The Cars tab and the repair issue no longer change for a moment
  when Home Keeper reloads, and no repair issue stays after you disable Car Keeper.
- **Lost odometer sensors.** When you rename the odometer sensor of a car, the car follows
  it. A repair issue shows if the sensor has no reading for some days.
- **Events of deleted cars.** A deleted car now fires `car_keeper_service_removed` for each
  of its service records.

## [0.1.0b2]

### Fixed

- **Distance tasks in another unit.** A Home Keeper task now comes due at the right
  distance for a car in miles in a metric home, or in kilometers in a US home. Check the
  odometer and the service readings of such a car, because a task done in Home Keeper could
  store them in the wrong unit.

## [0.1.0b1]

### Added

- **[Home Keeper companion](https://prestomation.github.io/ha-car-keeper/docs/guide/installation).**
  Car Keeper adds a Cars tab to the Home Keeper panel and shows a repair issue when Home
  Keeper is missing or too old.
- **[Garage of cars](https://prestomation.github.io/ha-car-keeper/docs/guide/garage).**
  Add each car of the household with its make, model, fuel, VIN, plate and distance unit.
  A new car can start with common jobs for its fuel type, which you check against the
  manual.
- **[Odometer for each car](https://prestomation.github.io/ha-car-keeper/docs/guide/odometer).**
  Type the odometer reading, or let Car Keeper follow an odometer sensor of the car. A
  reading cannot go down, and a sensor that goes down twice shows a repair issue.
- **[Due jobs](https://prestomation.github.io/ha-car-keeper/docs/guide/jobs).** Each
  job is due at its distance or its time, whichever comes first. Car Keeper warns you
  1,000 km (600 miles) or 30 days before, and you can change this for each car or job.
- **[Service log](https://prestomation.github.io/ha-car-keeper/docs/guide/jobs).** Log
  a service with its date, reading, shop and cost, and the jobs that it did. Each user of
  Home Assistant can log a service and read the full history.
- **[Car entities](https://prestomation.github.io/ha-car-keeper/docs/guide/overview).**
  Each car gets an odometer sensor, the next due distance and date, a status sensor, an
  overdue binary sensor and a to-do list of the due jobs. A check on the to-do list logs
  the service.
- **[Dashboard cards](https://prestomation.github.io/ha-car-keeper/docs/guide/cards).**
  The garage card shows each car with its status and its next job. The car card lets any
  user type a reading or mark a job done. Each card can have a minimum and a maximum height.
- **[Car Keeper services](https://prestomation.github.io/ha-car-keeper/docs/guide/services).**
  An automation can type a reading or log a service with the same rules as the tab.
  Events tell an automation when a job is due soon or overdue.
- **[Home Keeper reminders](https://prestomation.github.io/ha-car-keeper/docs/guide/home-keeper).**
  Each car is an appliance in Home Keeper, and each job is a task with the reminders of
  Home Keeper. A job done in Home Keeper logs a service in Car Keeper, and a service in Car
  Keeper marks the task done.
- **[Parts and stock](https://prestomation.github.io/ha-car-keeper/docs/guide/home-keeper).**
  A job can take parts of a Home Keeper appliance, such as an oil filter. Home Keeper takes
  them off the stock when the job is done.
- **[Car integration presets](https://prestomation.github.io/ha-car-keeper/docs/guide/presets).**
  Home Keeper 0.38.0b5 and later get presets for 12 car integrations, such as Volvo, Kia
  and Mercedes-Benz. A preset makes a Home Keeper task when the car reports a service due
  soon, low oil life or a warning.
