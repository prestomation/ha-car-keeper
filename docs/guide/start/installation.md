# Installation

Car Keeper is a custom integration for Home Assistant Marketplace.
It requires Home Assistant 2026.1 or later, and Home Keeper.

## Install Home Keeper first

1. Install Home Keeper, as its
   [installation steps](https://github.com/prestomation/ha-home-keeper#installation) say.
2. Restart Home Assistant.
3. Add the Home Keeper integration in **Settings → Devices & services → Add
   integration**.

The Cars tab needs Home Keeper version 0.35.0 or later.

## Install Car Keeper

1. Go to **Settings → Marketplace** and add `https://github.com/prestomation/ha-car-keeper`
   as a custom repository of the type **Integration**, or
   [open it in Marketplace](https://my.home-assistant.io/redirect/hacs_repository/?owner=prestomation&repository=ha-car-keeper&category=integration).
2. Install **Car Keeper** and restart Home Assistant.
3. Go to **Settings → Devices & services → Add integration**, and select **Car Keeper**.
4. Select the distance unit of a new car: kilometers or miles. The default comes from the
   unit system of Home Assistant.
5. Select **Submit**.

With Home Assistant before 2026.11, use HACS: the same link opens it there.

The Home Keeper panel then has a **Cars** tab. Open it from the Home Keeper entry in the
sidebar.

To change the unit of a new car later, open **Settings → Devices & services → Car
Keeper** and select **Configure**. A car that you added keeps its own unit.

## Update Car Keeper

1. In Marketplace, open **Car Keeper** and update it.
2. Restart Home Assistant.

Car Keeper reads the stored data of an older version with no manual step. The changes of
each version are in the
[release notes](https://prestomation.github.io/ha-car-keeper/docs/release-notes).

To test a beta version, open **Car Keeper** in Marketplace. In the ⋮ menu, turn on
**Include pre-releases**. Then select **Install another version** in the same menu.

Update Home Keeper and Car Keeper together. A new Car Keeper can need a new Home Keeper.
The [setup messages](#setup-messages) name the oldest Home Keeper that works.

## Setup messages

If Home Keeper is not ready, the setup stops with 1 of these messages:

| Message | What to do |
|---|---|
| Car Keeper requires Home Keeper. | Install Home Keeper from Marketplace, restart Home Assistant, then add Car Keeper again. |
| Add the Home Keeper integration first. | Add the Home Keeper integration, then add Car Keeper again. |
| Update Home Keeper to version 0.35.0 or later. | Update Home Keeper in Marketplace, restart Home Assistant, then add Car Keeper again. |

## Repair issues

If Home Keeper goes away after the setup, Car Keeper keeps its data. The cards, the
entities and the services still work. **Settings → Repairs** shows 1 of these issues:

- **Home Keeper is not installed.** Install Home Keeper from Marketplace and restart Home
  Assistant.
- **Home Keeper is not set up.** Add or enable the Home Keeper integration.
- **Home Keeper is too old.** Update Home Keeper.

While the issue shows, the Cars tab and the Home Keeper tasks are off. When Home Keeper is
ready again, the issue goes away. The tab and the tasks then come back with no restart.

## Data

Car Keeper is 1 JSON document in `.storage/car_keeper`. The document is in each Home
Assistant backup.
