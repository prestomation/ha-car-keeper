---
title: Writing style
summary: The shared style guides, the project text rules and the glossary for Car Keeper.
---

# Writing style

All English text in this project follows the shared style guides. They hold the generic
rules. This file is the project layer.

```text
Style: prestomation/style-guides
```

## The shared guides

Read the files on the `main` branch of <https://github.com/prestomation/style-guides>.
Do not copy or pin them.

| Layer | File | Covers |
| --- | --- | --- |
| L0 | [base/base.md](https://github.com/prestomation/style-guides/blob/main/base/base.md) | W-, S-, P-, V- and T- rules for all text |
| L0 | [base/checklist.md](https://github.com/prestomation/style-guides/blob/main/base/checklist.md) | The checklist before a commit |
| L1 | [oss/docs.md](https://github.com/prestomation/style-guides/blob/main/oss/docs.md) | D- rules for user docs and strings |
| L1 | [oss/ui-text.md](https://github.com/prestomation/style-guides/blob/main/oss/ui-text.md) | U- rules for text in the UI |
| L1 | [oss/changelog.md](https://github.com/prestomation/style-guides/blob/main/oss/changelog.md) | C- rules for `CHANGELOG.md` |
| L1 | [oss/pull-requests.md](https://github.com/prestomation/style-guides/blob/main/oss/pull-requests.md) | R- rules for PR text and review comments |
| L1 | [oss/issues.md](https://github.com/prestomation/style-guides/blob/main/oss/issues.md) | I- rules for issue text |
| L1 | [oss/replies.md](https://github.com/prestomation/style-guides/blob/main/oss/replies.md) | Y- rules for replies to outside people |
| L1 | [oss/owner-voice.md](https://github.com/prestomation/style-guides/blob/main/oss/owner-voice.md) | O- rules for text the maintainer posts |

A rule ID is stable. If the shared repo removes a rule, its `removed.md` gives the ID.
The changelog rules of this project are in [changelog-and-release.md](changelog-and-release.md).
The PR body layout and the issue rules are in [pr-workflow.md](pr-workflow.md).

## Overrides

- None. Car Keeper adds the rules below and changes no shared rule.

## Scope

These rules apply to user docs (`README.md`, `CHANGELOG.md`, `docs/`,
`website/docs/intro.md`), user-facing strings (`strings.json`, `services.yaml`,
`locales/en.json`, logs and exceptions), code comments, PR text, review replies and chat
replies.

- Other locales are translations (D-10). The key checks are in
  [testing.md](testing.md#translations).
- D-08 applies to the labels in `locales/en.json` and `strings.json`.
- D-09 applies to each description in `services.yaml`.

## Extra rules

- **W-02 words.** Write "show", not "expose".
- **W-10 names.** Home Assistant, HACS, Home Keeper, Car Keeper, iPhone and Android take no
  article.
- **V-01 and D-02 opener.** Start a feature section with a fact, such as "Car Keeper supports
  a `todo` list of the jobs that are due for each car". Do not open with a scene from daily
  life.
- **V-03 verbs.** The software does not carry, learn or refuse. It supports, stores, reads,
  writes, adds, removes and marks.
- **T-04.** The ban on "not X but Y" and other contrast formulas stays in all text, no exception.
- **T-05 to T-10 are strict** for `CHANGELOG.md` and all user documentation.

## Vale

- `.vale.ini` uses 3 styles: the pinned `ai-tells` package, the shared `STE` package and
  the local `Project` style. `vale sync` gets `STE.zip` from the `latest` release of the
  shared repo.
- `styles/Project/` holds only the words of this project for V-03. Put a generic token in
  the shared `STE` style. Put a project noun here.
- If the `STE` Vale style and `ai-tells` disagree, `STE` wins. Disable the Vale rule for
  that line with an inline comment.
- Vale reads a whole list as one block, and its regexes cross sentence ends. Do not start
  2 sentences in a row with the same word, or `StackedAnaphora` fires.
- Do not start a list item with a bold noun phrase and a colon, such as
  "**The dashboard card**: ...". `LabelAndExplain` fires on "The X:" and "A X:".
  A bold UI name with no article, such as "**Two-way sync**: turn this off", is
  acceptable.
- Run `vale <file>` on each documentation file that you change. How the `vale` CI job runs
  is in [ci-and-ha-versions.md](ci-and-ha-versions.md#vale).

## Glossary of approved names

W-01 applies these names. Use these names and no others for these things.

| Use this | Not this | Note |
| --- | --- | --- |
| car | vehicle, auto | 1 vehicle of the household. |
| odometer | mileage, km counter | The total distance of a car. |
| reading | value, mileage | 1 odometer value at 1 time. |
| job | task, interval item | 1 kind of maintenance of 1 car, such as engine oil. In code: an item. |
| service record | visit, maintenance record | 1 visit to a shop or 1 job at home. It can do many jobs. A short form is "service" where the context is clear. |
| limit | deadline, due point | The distance or the date at which a job is due. |
| warning window | lead time, reminder | The distance or the days before a limit when a job is soon. |
| starter job | template, default | A common job with a common interval, which the user edits. |
| person | member, reader | A Home Assistant `person`. |
| tab | Cars page, admin UI | The Cars tab of the Home Keeper panel. |
| card | dashboard card, Lovelace card | The garage card or the car card. |
| Home Keeper | HK, the parent integration | The integration that Car Keeper requires. |
| admin | administrator, owner | |
| user | member | A Home Assistant user. "non-admin user" is permitted. |
| Home Assistant | HA | `HA` is permitted in code comments and PR text. |
| service | action | A `car_keeper.*` service of Home Assistant. Home Assistant renamed services to actions. This project keeps "service". |
| event | signal, notification | A Home Assistant bus event. |
| websocket command | ws command, socket call | |
| config entry | integration entry, entry | |
| AI agent | assistant, AI assistant, chatbot, LLM, model | Any tool a user asks to write or read data for them. |

Service and code names keep their identifiers. `add_car` stays `add_car` in code and
in a code span. Add a row when a new name appears. A name in this table is a technical
name, so it can be a noun or a verb as listed, and it can appear in a heading.
