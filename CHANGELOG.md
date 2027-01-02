# Changelog

All changes to this project that a user can see are in this file. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). `manifest.json` `version`
is the single source of truth (see `RELEASE.md`).

## [0.1.0b6]

### Fixed

- **Odometer after correction.** If you correct or delete a service with a wrong reading, the
  odometer of the car now goes back too. If you deleted such a service with an earlier version, use
  **Correct odometer** 1 time.
- **Double tap on Done.** 2 fast taps on **Done** or **Save** now log 1 service. Before, they
  logged 2.
- **Name in Home Keeper.** A new task or appliance from Car Keeper now shows "Managed by Car
  Keeper" in Home Keeper. Before, it showed "Managed by {name}", and a record from an earlier
  version still does.

## [0.1.0b5]

### Added

- **[Odometer correction form](https://prestomation.github.io/ha-car-keeper/docs/guide/odometer).**
  An admin can set the true reading of a car on its page, also a lower one. The form also
  takes an offset for a new instrument cluster.
- **[Warning window fields](https://prestomation.github.io/ha-car-keeper/docs/guide/jobs).**
  The forms of a car and a job now have the distance and the days before a limit, under
  **Advanced**.
- **[Due date fields](https://prestomation.github.io/ha-car-keeper/docs/guide/jobs).**
  Add car asks for the dates of the registration, the insurance and the inspection. The form
  of a date job has its date, so you can correct it.

### Changed

- **Breaking: starter date jobs.** Car Keeper now adds a starter date job only with a date.
  Such a job was due today before, so each new car was overdue. The services `add_car` and
  `apply_templates` return the ids of these jobs in `left_out`.
- **Breaking: no unit option.** The setup question and the **Configure** form for
  the distance unit of a new car are gone. Use the Settings page of the Cars tab for it. A unit
  that you selected before stays.
- **Breaking: starter job settings.** The service `set_settings` now keeps each starter job
  and each field that `templates` leaves out. Before, it replaced all of them. Use `null` for a
  starter job to get its built-in values again.

### Fixed

- **Import with an invalid record.** An import now checks each record and reports each error
  with no change to your data. If an import broke Car Keeper before, this version starts
  again and corrects the stored record.
- **Import over a car.** An import keeps each field that the file does not have, such as
  the VIN. It also converts the distances to the unit of your car. An old export no longer
  takes the odometer back.
- **Typed text in forms.** A new odometer value or a Home Keeper change no longer clears the
  text in an open form. The text also stays when a save fails. If you leave the page before
  the reply, the error shows as a message.
- **Unit change in open forms.** If another admin changes the distance unit of a car, its
  open forms drop the typed text and say so, so no distance is saved in the wrong unit.
- **Offset with no reading.** **Correct odometer** and the service `correct_odometer` can now
  change only the offset. The save no longer takes a newer reading back.
- **Settings of 2 admins.** A save in Settings now sends only your changes, so it no longer
  takes back a change that another admin made before it.
- **Starter job with no interval.** Settings now refuses a starter job with no distance and
  no time. Before, **Add car** failed with such a job.
- **Dates of other centuries.** Car Keeper now takes only dates from the year 1900 to 2999,
  because other dates stopped the Home Keeper tasks. It corrects a stored one at the next start.
- **Too large readings.** A typing error or a broken sensor can no longer give an odometer
  value above 10,000,000. After a restart, such a value was gone.
- **Import of settings.** An import now keeps the starter job settings that the file does not
  have. It also takes a job with no limit, with a warning.
- **Refresh during your work.** A refresh no longer clears a half-typed date or stops a click.
- **Half-typed dates.** A save no longer clears a saved date when the date field is not complete.
- **Tasks with no interval.** A job with no interval no longer gets a monthly task in Home Keeper.
- **Unit change on the card.** A new distance unit now clears the typed reading on the car card.
- **Card with no data.** A card now shows that it loads, or the error, in place of "No cars
  yet".
- **Keyboard in Log service.** Escape closes the dialog, and the Tab key stays in it. The
  question **Delete car** now closes when you open another page.
- **Next job of a car.** The card and the page of a car now show the same job first.
- **Data after a reconnect.** The Cars tab and the cards now read the data again when the
  connection to Home Assistant comes back.
- **Days left after midnight.** An open card, the Cars tab and the date sensor now show the
  correct days left each day.
- **Starter jobs on a phone.** The table in Settings now shows its full right column.
- **Event example.** The example in the guide no longer prints "None km left".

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
