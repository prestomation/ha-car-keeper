---
title: Developing Car Keeper
summary: How to run the tests of Car Keeper, and the automated checks that guard each pull request, for contributors.
---

# Develop Car Keeper

The workflow, the branch rules and the release steps are in [AGENTS.md](../AGENTS.md) and
[RELEASE.md](../RELEASE.md). The detail of each topic is in `.amazonq/rules/`.

## Run the tests

The tiers, cheapest first, are in [`.amazonq/rules/testing.md`](../.amazonq/rules/testing.md).

```bash
bash ci/setup-ci-deps.sh            # all CI dependencies into .venv
bash ci/test-python-unit.sh         # pure unit, no Home Assistant
bash ci/test-python-component.sh    # in-process Home Assistant, fake Home Keeper
bash ci/test-frontend.sh            # vitest
bash ci/e2e-up.sh                   # Docker and Playwright, with the real Home Keeper
ruff check . && ruff format --check . && mypy custom_components/car_keeper
python3 ci/docs.py check
```

> **Warning:** run the component tier and the Docker integration tier in separate pytest
> runs. `pytest-homeassistant` pulls in `pytest-socket`, which blocks
> the real network that the Docker tier needs.

## Guardrails

Each check catches a failure that leaves no trace on its own. The workflow and the
conventions behind them are in [`AGENTS.md`](../AGENTS.md) and
[`.amazonq/rules/`](../.amazonq/rules/).

**On every pull request:**

| Guardrail | Where | What it catches |
|---|---|---|
| **ruff** lint and format | `lint.yml` | Style and format drift in the Python code. |
| **mypy**, strict, with Home Assistant | `lint.yml` | Type errors against the real Home Assistant API, from `requirements-typing.txt`. |
| **Pure core with no Home Assistant** | `test.yml` (`unit-no-ha`) | A Home Assistant import in a pure module. The job installs only `pytest`, `PyYAML` and `hypothesis`. |
| **Oldest Home Assistant** | `test.yml`, `integration.yml` | A change that breaks the oldest supported Home Assistant, which `ci/oldest-ha.env` names. |
| **Stale Home Assistant resolve** | `ci/check-ha-version.py` | pip that goes back to an old Home Assistant on an old Python, while the job stays green. |
| **Prose linting** | `lint.yml` (vale) | AI-writing tells and breaks of the shared STE rules in the docs and the strings that Home Assistant shows. Scoped to the changed lines. |
| **Docs audit** | `lint.yml` (`docs-audit`, `ci/docs.py check`) | A design doc that no longer matches its code, a source file that no design doc covers, a doc over its cap, history in a doc, a broken link, and a reference to a file or function that does not exist. |
| **CHANGELOG release gap** | `ci/check-changelog-release-gap.py` | An entry in a section that is already tagged, `manifest.json` and `PANEL_VERSION` that differ, and a top section that no version bump releases. |
| **CHANGELOG Docs lines** | `ci/release-issues.py --check-docs` | A bullet of the top section with `Fixes #N` and no `Docs:` line, and a `Docs:` page that is not a guide page in git or not a page of the built site. |
| **The test tiers** | `test.yml`, `integration.yml`, `e2e.yml` | Pure unit, in-process Home Assistant with a fake Home Keeper, Docker with the real Home Keeper, and Playwright at desktop and phone width. |
| **Mutation testing at 80%** | `mutation.yml` | A test that runs a line and asserts nothing that would catch a wrong line. Scoped to the changed code. |
| **Coverage comment** | `pytest_coverage.yml` | New code with no test, shown in the review. |
| **Translation parity** | `tests/unit/test_translations_parity.py`, `frontend/test/i18n-parity.test.js` | A missing key, a different `{placeholder}` and English text in another locale, for 17 languages. |
| **Localized exceptions** | `tests/unit/test_exception_translations.py` | An error that a user can see with no `translation_key`, and a key with no message. |
| **Exact shapes** | `tests/unit/test_shapes.py` | A record or reply key that changed name on both sides of a round trip. |
| **Blocking calls** | `tests/component/conftest.py` (`blockbuster`) | Code of the integration that blocks the event loop in a component test, such as a file read or a `sleep`. |
| **Noise budget** | `integration.yml` (`noise`), `tests/noise` | An action that writes more logbook rows, events, store writes or reloads than `tests/noise/baseline.json` allows. |
| **Upgrade** | `integration.yml` (`upgrade`), `tests/upgrade` | Data or a tab that an update of Home Assistant and Home Keeper loses. |
| **Outline audit** | `tests/e2e/tests/outline-audit.spec.ts` | A control whose border or focus ring is cut or has a gap, at desktop and phone width. Add each new view to `VIEWS`. |
| **Confirmed deletes** | `frontend/test/destructive-scan-parity.test.js` | A delete or an import that runs with no `confirmDestructive` question, by a function name or by a service string such as `this._run('delete_car', ...)`. |
| **Open reads** | `tests/unit/test_projections.py` | A read that hides a field from a user who is not an admin. |
| **Home Assistant log gate** | `integration.yml`, `ci/check-ha-log.py` | A warning or an error from `custom_components.car_keeper`, a "Detected blocking call", a slow callback, a coroutine that nobody awaited or a deprecation notice in the log of the Docker container. Home Keeper's own records do not count. |
| **State machines** | `tests/unit/test_*_stateful.py` | A transition of the odometer, the job status, the service history, the full document, the Home Keeper sync or the preset registration that breaks an invariant of its Hypothesis model. CI runs them with `CK_STATEFUL_EXAMPLES=1000`. |
| **Fixed property runs** | `tests/unit/hypothesis_profiles.py`, `tests/frontend/fc-profile.js` | A property test that passes or fails by luck. CI runs Hypothesis derandomized and fast-check with a fixed seed. An unknown profile name fails the run. |
| **Fixed points** | `tests/unit/test_import_export.py` | An import of an export that loses or changes a field, and a second import that changes the data. |
| **Live state of the tab and the cards** | `frontend/test/refresh-model.test.js` (fast-check) | A second `get_state` call while 1 is in flight, an old reply over a new one, a change that no read follows, and a subscription that stays open out of the document or does not come back with it. |
| **Tab routes** | `frontend/test/route-property.test.js` (fast-check) | A route that does not read back from its path, and a path that throws instead of opening the garage. |
| **Shared rules** | `tests/fixtures/shared/`, `frontend/test/shared-corpus.test.js` | A TypeScript copy of a rule that gives another output than the Python rule for the same case. |
| **Parity markers** | `lint.yml` (`docs-audit`), `ci/parity.py`, `tests/unit/test_ci_parity.py` | A shared function with a marker on 1 side only, a marker above the wrong function, and a registered pair that the corpus tests do not call. |
| **Pure core** | `tests/unit/test_pure_core.py` | A Home Assistant import in a pure module, and a module map that does not match the code. |
| **API-surface drift** | `tests/unit/test_api_surface.py` | A service, event, payload field, websocket command, entity platform or HTTP view added to 1 registry and not to `api_surface.py`. |
| **Generated API reference** | `tests/unit/test_generate_api_docs.py` | A surface in `api_surface.py` that the reference page leaves out. |
| **Seeded fixture** | `tests/unit/test_integration_fixture_clean.py` | A local Docker run committed into the seeded config entries of Home Keeper and Car Keeper. |
| **Docs site build** | `docs-preview.yml` | A guide page with no sidebar entry, a broken link or anchor, and a missing image. Posts a preview link. |
| **Walkthrough capture** | `walkthrough-preview.yml` | A tour that no longer runs. A failed capture fails the check. |
| **Preset rows** | `tests/unit/test_presets.py`, `ci/check_preset_keys.py` (`preset-keys.yml`) | A car preset row that the Home Keeper validator refuses, a preset id that changed (golden file), and a key that is not in its integration at the pinned commit or, each week, upstream. |
| **Home Keeper presets pin** | `ci/home-keeper-presets.env`, `tests/unit/test_home_keeper_pin.py` | A lane that runs a Home Keeper with no `register_presets`, or 2 places with different tags. |
| **Pinned actions and read-only tokens** | `tests/unit/test_ci_action_pins.py` | A third-party action that is not pinned in a job that can write. |
| **HACS validation and hassfest** | `test.yml`, `hacs.yml` | Manifest, brand and repository problems that block an install. |
| **Release consistency** | `release.yml` | A `manifest.json` version, `PANEL_VERSION` and CHANGELOG section that disagree. |
| **Release publish gate** | `release.yml`, `tests/unit/test_ci_release_publish_gate.py` | A tag, a release or a docs deploy from a branch other than `main`, or from a dry run. |

**After a release:** `notify-issues` in `release.yml` comments on each `(Fixes #N)` issue
that the release names, and closes it on a stable release (`ci/release-issues.py`).

**Nightly, gating nothing:** `ha-beta.yml` runs the Docker, browser and upgrade tiers against
the Home Assistant beta and type-checks against a pre-release, then files and closes 1
reusable issue. It also runs each model test with new random inputs (`CK_STATEFUL_EXAMPLES=5000`
and `CK_FC_PROFILE=long`). A failure files a second issue, which a person closes.

**In review:** the PR body (`.github/pull_request_template.md`) has these parts.

- A desktop screenshot and a phone screenshot of each changed UI surface.
- A walkthrough step for each new UI feature.
- The **One-way doors** and **Security** sections.
