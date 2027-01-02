---
title: Cars tab and cards
summary: The Cars tab in the Home Keeper panel, the dashboard cards, and how Car Keeper serves and registers the bundles.
implements:
  - custom_components/car_keeper/frontend_assets.py
  - custom_components/car_keeper/card.py
  - custom_components/car_keeper/card_resource.py
  - custom_components/car_keeper/frontend/src/*.ts
  - custom_components/car_keeper/frontend/src/locales/*.ts
related: [architecture, home-keeper-link]
source_hash: 4180a70e822f
---

# Cars tab and cards

The frontend is 2 ES modules: the Cars tab, which the Home Keeper panel loads for admins, and
the card bundle, which any user adds to a dashboard. Both are plain custom elements with no
runtime framework, as in Home Keeper Library.

## Goals

- **G1. The URL is the state.** Every page of the tab has a URL.
- **G2. Same data everywhere.** The tab and the cards read 1 state from `get_state`.
- **G3. Translated.** Every label comes from the locale tables of the 17 languages.
- **G4. Safe markup.** All user content goes through `escapeHTML`.

## Non-goals

- Management in a card. A card has only the 2 controls of the use of a car.
- A router or a component framework.

## Design

### Bundles

- `frontend_assets.async_register` serves `frontend/dist/` at `/car_keeper_static`. Home
  Assistant serves a static path before authentication, so the path holds only the built
  bundles. CI builds them, and git ignores them.
- `cars-tab.js` defines `home-keeper-cars-tab`. The Home Keeper panel imports it.
- `car-keeper-card.js` defines `car-keeper-garage-card` and `car-keeper-car-card`, and adds
  both to the card picker.
- `card.async_register_card` adds the card bundle as a Lovelace resource of type `module`,
  or with `frontend.add_extra_js_url` when the resources are in YAML. Only 1 path runs.
  `card_resource.plan_card_resource` is the pure plan that leaves exactly 1 resource row.

### The tab

The Home Keeper panel sets `hass`, `narrow`, `route` and `host`. The `route` setter is the
only place that changes the view. The tab moves only with `host.navigate`: opening a page
pushes, and closing the Log dialog or deleting a car replaces.

| Path | View |
|---|---|
| `/` | The garage: a tile for each car with its status and its next job. |
| `/car/<id>` | 1 car: the odometer and its correction, jobs, service history, car details. An unknown id shows the gone notice. |
| `/car/<id>/log` | The car with the Log service dialog open. It is the only dialog with a URL. |
| `/add` | Add car, in 3 steps: details, odometer, starter jobs with the due dates. |
| `/settings` | The unit of a new car, the starter job overrides, and the car presets in Home Keeper with their status ([presets](presets.md)). |

`utils.parseRoute` reads the path, and `utils.buildPath` writes it. The filters of a view
are `;key=value` parameters on the last segment, because the host gives the tab only the
path. A path with a bad escape, such as `%zz`, opens the garage. fast-check tests check
that each route reads back from its path. A change calls the websocket twin of a service
(`api.call`). A refused call shows the message of the server.

### Live state

The tab and the cards read `get_state` and subscribe to the `changed` messages through
`live.LiveState`, which runs the pure machine `refresh.refreshStep`. The machine keeps at
most 1 `get_state` call in flight. A change during a load starts exactly 1 more load
after it, so an older reply never overwrites a newer one. The element subscribes while it
has `hass` and is in the document, and reads again when it comes back, as a card does
after a view switch. When the subscription opens, the element reads once more, because a
change before that sent no message. The websocket library opens the subscription again after a
lost connection, but the server sends no message for the changes in between. So the element
hears the `ready` event of the connection and reads again. fast-check model tests run random
commands against the machine and against `LiveState` with a fake connection, and check these
rules after each step.

- `views.ts` makes the HTML of each view from the state. It is pure.
- `model.ts` holds the rows of each view, the service data of each form and the 2 form state
  machines, Log service (`logReduce`) and Add car (`addReduce`). fast-check model tests run
  random action lists against each reducer and a small model.
- `dialog.confirmDestructive` asks before each delete. A store change during the question
  keeps the dialog open. The confirm button names the action, Cancel has the focus, and
  Tab and Escape follow the confirm dialog of Home Keeper. A car delete shows the count of
  its jobs and service records (`model.carRecordCounts`).
- The Log service dialog has the same keys (`dialog.dialogKey`). It takes the focus when it
  opens, and the button that opened it gets the focus back. A route change and a removed tab
  end an open question (`dialog.closeQuestion`).
- The link to the appliance shows only for a path of Home Assistant (`views.safeLink`).
- Each control has a `data-k`. `dom.renderKeepFocus` never takes the control with the focus out
  of the document, so a half-typed date stays. A render waits while a button is down
  (`dom.Press`), because a click needs the same button for the press and the release.
- A half-edited date has the value "". So the draft does not take it, and a save stops at it
  (`dom.inputComplete`).

### Open forms

`drafts.draftsStep` is the pure state of the forms of a car, a job, a service record, the odometer
and the settings. A draft holds only the touched controls. `drafts.shown` puts them on top of the
stored record, so a sensor reading or a sync write never takes typed text away.

- A save sends only the touched controls, and the backend keeps each field that is absent.
- The draft ends when the save and the next read are done. A failed save keeps it, with the
  error in the form. Text typed after the save started stays.
- An error that the tab finds before a call changes nothing while a save is in flight.
- A new unit of the car drops its drafts with typed text, with a message, because the
  distances are in the old unit. The Log service form gets the new odometer value.
- A reply to a closed form changes no form, and its error shows as a toast. Another page ends
  each draft. The Log service dialog is on the same page.
- The form of a service record opens in the place of the record. `model.serviceData` gives its
  changed fields. It never sends `parts_used`.
- The **Parts** list of a job comes from the public service `list_assets` of Home Keeper, each
  time a job form opens. `parts.ts` is its pure code. With no reply there is no list, and a save
  sends no parts. A part that the user did not touch stays as it is, also a deleted one.
- The warning window is behind **Advanced** in the forms of a car and of a job.

A fast-check model test runs typing, store updates, unit changes, navigation, saves, refused
saves, failures and late replies in random order.

### The cards

The garage card shows each car with its odometer, its status and its next job. The car card
(`car_id`) shows 1 car and its jobs. It types a reading and marks a job done, and has no
other control. `max_height` is a number of pixels: above it, the list scrolls inside the
card. `min_height` is a number of pixels too, and keeps the card at least that tall. It is
not above `max_height`. `cleanConfig` in `card.ts` checks the config. With no state yet, a
card shows the loading text or the error of the read. A later error shows above the content.

### Text and style

- `i18n.ts` picks the table of the Home Assistant language, then its base language, then
  English. `t` and `tn` fall back to English, then to the key. `en-GB` is a partial table
  with only the British spellings.
- `styles.ts` defines `--ck-*` tokens from the Home Assistant theme variables.

## Trade-offs

- **Plain custom elements** over **a framework**: the bundles stay small and match Home
  Keeper Library.

## One-way doors

- The element names `home-keeper-cars-tab`, `car-keeper-garage-card` and
  `car-keeper-car-card`, and the card options `title`, `car_id`, `max_height` and
  `min_height`.
- The tab paths `/car/<id>`, `/car/<id>/log`, `/add` and `/settings`.
- The bundle names `cars-tab.js` and `car-keeper-card.js`, and the Lovelace resource path
  under `/car_keeper_static`.
