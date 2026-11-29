"""Backend translation parity gates (no HA harness required).

``strings.json`` is the source of truth. Every ``translations/<lang>.json`` must:
  * have identical key structure (no missing/extra keys),
  * use the same ``{token}`` placeholder set per key, and
  * not leak untranslated English values (byte-identical to the source), except
    for a tiny reviewed allowlist.

``translations/en.json`` must equal ``strings.json`` exactly (HA convention).
"""

from __future__ import annotations

import fnmatch
import json
import re
from pathlib import Path

import pytest

_COMPONENT = Path(__file__).resolve().parents[2] / "custom_components" / "car_keeper"
_STRINGS = _COMPONENT / "strings.json"
_TRANSLATIONS = _COMPONENT / "translations"

# Keys whose value is the same word in English and in the language (reviewed
# cognates such as Diesel, Hybrid, Sensor, Model, Name and OK). Keyed by locale, as
# ``fnmatch`` patterns of dotted key paths.
_COGNATE_IDENTICAL: dict[str, set[str]] = {
    "ca": {
        "selector.odometer_source.options.entity",
        "services.*.fields.cost.name",
        "services.*.fields.document.name",
        "services.*.fields.model.name",
        "services.*.fields.notes.description",
        "services.*.fields.notes.name",
    },
    "cs": {
        "selector.fuel.options.hybrid",
        "selector.fuel.options.plug_in_hybrid",
        "services.*.fields.model.name",
    },
    "da": {
        "entity.sensor.status.state.ok",
        "selector.fuel.options.diesel",
        "selector.fuel.options.hybrid",
        "selector.odometer_source.options.entity",
        "selector.unit.options.mi",
        "services.*.fields.model.name",
    },
    "de": {
        "entity.sensor.status.state.ok",
        "selector.fuel.options.diesel",
        "selector.fuel.options.hybrid",
        "selector.odometer_source.options.entity",
        "services.*.fields.name.name",
    },
    "es": {
        "selector.odometer_source.options.entity",
    },
    "fi": {
        "selector.fuel.options.diesel",
    },
    "fr": {
        "entity.sensor.status.state.ok",
        "selector.fuel.options.diesel",
        "selector.kind.options.date",
        "selector.unit.options.mi",
        "services.*.fields.date.name",
        "services.*.fields.document.name",
        "services.*.fields.notes.name",
    },
    "it": {
        "entity.sensor.status.state.ok",
        "selector.fuel.options.diesel",
        "services.*.fields.area_id.name",
    },
    "nb": {
        "entity.sensor.status.state.ok",
        "selector.fuel.options.diesel",
        "selector.fuel.options.hybrid",
        "selector.odometer_source.options.entity",
        "selector.unit.options.mi",
    },
    "nl": {
        "entity.sensor.status.state.ok",
        "selector.fuel.options.diesel",
        "selector.odometer_source.options.entity",
        "services.*.fields.document.name",
        "services.*.fields.model.name",
    },
    "pl": {
        "entity.sensor.status.state.ok",
        "selector.fuel.options.diesel",
        "services.*.fields.model.name",
    },
    "pt-BR": {
        "entity.sensor.status.state.ok",
        "selector.fuel.options.diesel",
        "selector.odometer_source.options.entity",
    },
    "sv": {
        "entity.sensor.status.state.ok",
        "selector.fuel.options.diesel",
        "selector.fuel.options.hybrid",
        "selector.odometer_source.options.entity",
        "selector.unit.options.mi",
    },
}
# Values that are the same in each language: the product name, and VIN, which is a
# standard code name.
_INTENTIONALLY_IDENTICAL: set[str] = {
    "config.step.user.title",
    "services.*.fields.vin.name",
}


def _allowed(key: str, patterns: set[str]) -> bool:
    return any(fnmatch.fnmatchcase(key, pattern) for pattern in patterns)


def _flatten(obj, prefix: str = "") -> dict[str, str]:
    out: dict[str, str] = {}
    if isinstance(obj, dict):
        for key, value in obj.items():
            out.update(_flatten(value, f"{prefix}.{key}" if prefix else key))
    elif isinstance(obj, str):
        out[prefix] = obj
    return out


def _placeholders(value: str) -> set[str]:
    return set(re.findall(r"\{(\w+)\}", value))


def _load(path: Path) -> dict[str, str]:
    return _flatten(json.loads(path.read_text(encoding="utf-8")))


_SOURCE = _load(_STRINGS)
_LOCALE_FILES = sorted(p for p in _TRANSLATIONS.glob("*.json"))
_PARTIAL = {"en-GB"}  # Only the keys whose text differs from English.
_NON_EN = [p for p in _LOCALE_FILES if p.stem != "en" and p.stem not in _PARTIAL]
_PARTIAL_FILES = [p for p in _LOCALE_FILES if p.stem in _PARTIAL]


def key_errors(lang: str, locale: dict[str, str]) -> list[str]:
    """The key problems of a table. A partial language may miss keys, never add one."""
    errors = [f"extra {k}" for k in locale if k not in _SOURCE]
    if lang not in _PARTIAL:
        errors += [f"missing {k}" for k in _SOURCE if k not in locale]
    return errors


@pytest.mark.parametrize("path", _PARTIAL_FILES, ids=lambda p: p.stem)
def test_partial_locale_has_known_keys_and_placeholders(path: Path):
    locale = _load(path)
    assert locale
    assert key_errors(path.stem, locale) == []
    for key, value in locale.items():
        assert _placeholders(value) == _placeholders(_SOURCE[key]), key


def test_only_the_partial_locale_may_miss_keys():
    """The exemption is for en-GB. Each other locale still fails on a missing key."""
    assert {"en-GB"} == _PARTIAL
    assert key_errors("en-GB", {}) == []
    assert key_errors("fr", {}) == [f"missing {k}" for k in _SOURCE]
    assert key_errors("en-GB", {"nope": "x"}) == ["extra nope"]
    assert {p.stem for p in _NON_EN} == {p.stem for p in _LOCALE_FILES} - {
        "en",
        "en-GB",
    }


def test_strings_and_en_are_identical():
    assert json.loads(_STRINGS.read_text(encoding="utf-8")) == json.loads(
        (_TRANSLATIONS / "en.json").read_text(encoding="utf-8")
    )


@pytest.mark.parametrize("path", _NON_EN, ids=lambda p: p.stem)
def test_key_parity(path: Path):
    locale = _load(path)
    assert set(locale) == set(_SOURCE), (
        f"{path.stem}: key mismatch "
        f"(missing={set(_SOURCE) - set(locale)}, extra={set(locale) - set(_SOURCE)})"
    )


@pytest.mark.parametrize("path", _NON_EN, ids=lambda p: p.stem)
def test_placeholder_parity(path: Path):
    locale = _load(path)
    for key, src_value in _SOURCE.items():
        assert _placeholders(locale[key]) == _placeholders(src_value), (
            f"{path.stem}: placeholder mismatch for '{key}'"
        )


@pytest.mark.parametrize("path", _NON_EN, ids=lambda p: p.stem)
def test_no_untranslated_leaks(path: Path):
    locale = _load(path)
    allow = _INTENTIONALLY_IDENTICAL | _COGNATE_IDENTICAL.get(path.stem, set())
    leaks = [
        key
        for key, src_value in _SOURCE.items()
        if not _allowed(key, allow) and locale[key] == src_value
    ]
    assert not leaks, f"{path.stem}: untranslated (identical to English): {leaks}"
