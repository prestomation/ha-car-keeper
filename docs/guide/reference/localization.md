# Localization

Car Keeper is translated into 17 languages. It follows the language setting of Home
Assistant.

| Code | Language |
|---|---|
| `ca` | Catalan |
| `cs` | Czech |
| `da` | Danish |
| `de` | German |
| `en` | English (United States) |
| `es` | Spanish |
| `fi` | Finnish |
| `fr` | French |
| `it` | Italian |
| `nb` | Norwegian Bokmål |
| `nl` | Dutch |
| `pl` | Polish |
| `pt-BR` | Portuguese (Brazil) |
| `ru` | Russian |
| `sv` | Swedish |
| `uk` | Ukrainian |
| `zh-Hans` | Chinese (Simplified) |

These are the same languages as Home Keeper.

## British English

`en-GB` has the British words, such as "tyre", "petrol" and "gearbox". Each other text is
the same as in `en`. To use it, set the language of your
Home Assistant profile to **English (United Kingdom)**.

## What is translated

- the Cars tab and the cards
- the config flow, the options and the repair issues
- the names of the entities
- the services and their fields
- the error messages
- the names of the starter jobs and of the Home Keeper tasks

The data that you type is not translated, such as the name of a car or of a job.

## Help with a translation

To correct a translation, open an issue or a pull request on
[GitHub](https://github.com/prestomation/ha-car-keeper). The texts are in
`custom_components/car_keeper/translations/` and in the `locales/` folder of the frontend.
