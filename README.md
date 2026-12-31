# Car Keeper

[![Integration Usage][usage-shield]][usage]
[![GitHub Downloads][downloads-shield]][releases]
[![GitHub Release][release-shield]][releases]
[![GitHub Release Date][release-date-shield]][releases]
[![GitHub Activity][commits-shield]][commits]
[![License][license-shield]](LICENSE)
[![hacs][hacs-shield]][hacs]
![Project Maintenance][maintenance-shield]
[![ko-fi][kofi-shield]][kofi]
[![Tests][tests-shield]][tests]
[![Lint][lint-shield]][lint]
[![HACS Validation][hacs-validation-shield]][hacs-validation]
[![HA Version][ha-version-shield]][ha-version]
[![Docs][docs-shield]][docs]

Car Keeper tracks the maintenance of the cars of a household in Home Assistant. It
records the odometer of each car, the jobs that are due by distance or by date, and the
service history.

> **Car Keeper requires [Home Keeper](https://github.com/prestomation/ha-home-keeper).**
> Install Home Keeper first. Car Keeper adds a **Cars** tab to the Home Keeper panel.
> Home Keeper keeps the tasks and the parts stock.

> 📖 **Full documentation** is at **<https://prestomation.github.io/ha-car-keeper/>**.
> The site is generated from `docs/`.

![The page of a car in the Cars tab](docs/images/car-detail-desktop.png)

## Features at a glance

- Each car has a name, a fuel type and the fields of its papers, such as the VIN and the
  plate.
- The odometer of a car comes from a sensor of a car integration, or from a reading that
  a user types.
- A maintenance job is due by distance, by time, or at the limit that comes first.
- A service record keeps the date, the reading, the jobs, the shop and the cost.
- Starter jobs have common intervals for a new car. Edit them to match the manual of the car.
- Each job becomes a Home Keeper task. A part of a job uses the parts stock of Home
  Keeper.
- Admins manage the cars in the **Cars** tab. Every user can use the dashboard cards to
  type a reading and mark a job done.
- Each car has a device with sensors for the odometer and the status of its jobs.
- Every data action is a `car_keeper.*` service for automations, scripts and voice.
  Each change fires a bus event.
- Car Keeper is localized in 17 languages and follows the language of Home Assistant.

## Installation

Car Keeper is a custom repository for Home Assistant Marketplace. It requires Home
Assistant 2026.1 or later and Home Keeper.

1. Install [Home Keeper](https://github.com/prestomation/ha-home-keeper#installation).
2. Go to **Settings → Marketplace** and add `https://github.com/prestomation/ha-car-keeper`
   as a custom repository of the type **Integration**, or
   [open it in Marketplace](https://my.home-assistant.io/redirect/hacs_repository/?owner=prestomation&repository=ha-car-keeper&category=integration).
3. Install Car Keeper and restart Home Assistant.
4. Add the integration from **Settings → Devices & services → Add integration → Car
   Keeper**.

With Home Assistant before 2026.11, use HACS: the same link opens it there.

The Home Keeper panel then has a **Cars** tab. The data is stored locally in 1 JSON
document, `.storage/car_keeper`.

## Documentation

- [User Guide](https://prestomation.github.io/ha-car-keeper/docs/intro): every feature,
  with screenshots. The pages are written in [`docs/guide/`](docs/guide).
- [Developer Guide](https://prestomation.github.io/ha-car-keeper/developer/integrating):
  the services, the events and the API reference.
- [Release notes](https://prestomation.github.io/ha-car-keeper/docs/release-notes).

## Development

- Backend: `custom_components/car_keeper/`. The pure core imports no Home Assistant code.
- Frontend: `custom_components/car_keeper/frontend/`, built with TypeScript and Rollup.
- Tests and guardrails: [docs/DEVELOPING.md](docs/DEVELOPING.md).

See [AGENTS.md](AGENTS.md) for the workflow and [RELEASE.md](RELEASE.md) for releases.

[usage-shield]: https://img.shields.io/badge/dynamic/json?color=41BDF5&logo=home-assistant&label=integration%20usage&suffix=%20installs&cacheSeconds=15600&url=https%3A%2F%2Fanalytics.home-assistant.io%2Fcustom_integrations.json&query=%24.car_keeper.total&style=for-the-badge
[usage]: https://analytics.home-assistant.io/
[downloads-shield]: https://img.shields.io/github/downloads/prestomation/ha-car-keeper/total.svg?style=for-the-badge
[releases]: https://github.com/prestomation/ha-car-keeper/releases
[release-shield]: https://img.shields.io/github/v/release/prestomation/ha-car-keeper?include_prereleases&style=for-the-badge
[release-date-shield]: https://img.shields.io/github/release-date-pre/prestomation/ha-car-keeper?style=for-the-badge
[commits-shield]: https://img.shields.io/github/last-commit/prestomation/ha-car-keeper?style=for-the-badge
[commits]: https://github.com/prestomation/ha-car-keeper/commits/main
[license-shield]: https://img.shields.io/github/license/prestomation/ha-car-keeper.svg?style=for-the-badge
[hacs-shield]: https://img.shields.io/badge/HACS-Custom-41BDF5.svg?style=for-the-badge
[hacs]: https://hacs.xyz/docs/faq/custom_repositories/
[maintenance-shield]: https://img.shields.io/badge/maintainer-%40prestomation-blue.svg?style=for-the-badge
[kofi-shield]: https://img.shields.io/badge/Ko--fi-donate-FF5E5B?style=for-the-badge&logo=kofi&logoColor=white
[kofi]: https://ko-fi.com/prestomation
[tests-shield]: https://img.shields.io/github/actions/workflow/status/prestomation/ha-car-keeper/test.yml?branch=main&label=tests&style=for-the-badge
[tests]: https://github.com/prestomation/ha-car-keeper/actions/workflows/test.yml
[lint-shield]: https://img.shields.io/github/actions/workflow/status/prestomation/ha-car-keeper/lint.yml?branch=main&label=lint&style=for-the-badge
[lint]: https://github.com/prestomation/ha-car-keeper/actions/workflows/lint.yml
[hacs-validation-shield]: https://img.shields.io/github/actions/workflow/status/prestomation/ha-car-keeper/hacs.yml?branch=main&label=HACS&style=for-the-badge
[hacs-validation]: https://github.com/prestomation/ha-car-keeper/actions/workflows/hacs.yml
[ha-version-shield]: https://img.shields.io/badge/Home%20Assistant-2026.1%2B-blue.svg?style=for-the-badge
[ha-version]: https://www.home-assistant.io/
[docs-shield]: https://img.shields.io/badge/docs-website-03a9f4.svg?style=for-the-badge
[docs]: https://prestomation.github.io/ha-car-keeper/
