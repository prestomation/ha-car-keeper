# Changelog

All changes to this project that a user can see are in this file. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). `manifest.json` `version`
is the single source of truth (see `RELEASE.md`).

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
- **Dates near year 9999.** A service with such a date no longer stops Car Keeper.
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
