"""Unit tests for the backend strings and their translations."""

from __future__ import annotations

import json
import re
from pathlib import Path

import ex.backend_i18n as i18n
import ex.const as const
import pytest

_DIR = (
    Path(__file__).resolve().parents[2]
    / "custom_components"
    / "car_keeper"
    / "backend_strings"
)
_SOURCE = json.loads((_DIR / "en.json").read_text(encoding="utf-8"))
# A word that is the same in English and in the language.
_SAME: set[tuple[str, str]] = set()


def _tokens(value: str) -> set[str]:
    return set(re.findall(r"\{(\w+)\}", value))


def parity_errors(
    lang: str, table: dict[str, str], source: dict[str, str]
) -> list[str]:
    """What is wrong with *table*. A partial language may miss keys."""
    partial = lang in const.PARTIAL_LANGUAGES
    errors = [f"extra key {k}" for k in table if k not in source]
    for key, value in source.items():
        if key not in table:
            if not partial:
                errors.append(f"missing key {key}")
            continue
        if _tokens(table[key]) != _tokens(value):
            errors.append(f"tokens of {key}")
        if not partial and table[key] == value and (lang, key) not in _SAME:
            errors.append(f"not translated {key}")
    return errors


def test_every_language_has_a_table() -> None:
    assert sorted(p.stem for p in _DIR.glob("*.json")) == sorted(
        (*const.LANGUAGES, *const.PARTIAL_LANGUAGES)
    )


@pytest.mark.parametrize("lang", [x for x in const.LANGUAGES if x != "en"])
def test_backend_string_parity(lang: str) -> None:
    table = json.loads((_DIR / f"{lang}.json").read_text(encoding="utf-8"))
    assert parity_errors(lang, table, _SOURCE) == []


@pytest.mark.parametrize("lang", const.PARTIAL_LANGUAGES)
def test_partial_table_holds_only_known_keys(lang: str) -> None:
    table = json.loads((_DIR / f"{lang}.json").read_text(encoding="utf-8"))
    assert table
    assert parity_errors(lang, table, _SOURCE) == []
    assert len(table) < len(_SOURCE)


def test_only_en_gb_may_miss_keys_or_repeat_english() -> None:
    """The exemption is for the partial languages. Each other language still fails."""
    assert const.PARTIAL_LANGUAGES == ("en-GB",)
    key = next(iter(_SOURCE))
    assert parity_errors("en-GB", {}, _SOURCE) == []
    assert parity_errors("en-GB", {key: _SOURCE[key]}, _SOURCE) == []
    assert parity_errors("fr", {}, _SOURCE) == [f"missing key {k}" for k in _SOURCE]
    assert (
        parity_errors("fr", {key: _SOURCE[key]}, _SOURCE)[0] == f"not translated {key}"
    )
    assert parity_errors("de", {}, _SOURCE) == [f"missing key {k}" for k in _SOURCE]
    assert parity_errors("en-GB", {"nope": "x"}, _SOURCE) == ["extra key nope"]


def test_en_gb_resolves_its_own_words_and_falls_back_to_english() -> None:
    assert i18n.language_chain("en-GB") == ("en-GB", "en")
    assert i18n.resolve_string("en-GB", "template.tire_rotation") == "Tyre rotation"
    assert i18n.resolve_string("en", "template.tire_rotation") == "Tire rotation"
    assert i18n.resolve_string("en-GB", "tab.title") == "Cars"


def test_language_chain() -> None:
    assert i18n.language_chain("pt-BR") == ("pt-BR", "pt", "en")
    assert i18n.language_chain("en") == ("en",)
    assert i18n.language_chain(None) == ("en",)


def test_resolve_string() -> None:
    assert i18n.resolve_string("en", "tab.title") == "Cars"
    assert i18n.resolve_string("de", "tab.title") == "Autos"
    assert i18n.resolve_string("de-CH", "tab.title") == "Autos"
    assert i18n.resolve_string("xx", "tab.title") == "Cars"
    assert i18n.resolve_string("en", "missing.key") == "missing.key"


def test_resolve_exception() -> None:
    assert i18n.resolve_exception("en", "not_loaded") == (
        "Car Keeper is not loaded. Try again after it starts."
    )
    assert i18n.resolve_exception("en", "not_a_key") == "not_a_key"


def test_all_strings_and_preload() -> None:
    titles = i18n.all_strings("tab.title")
    assert set(titles) == set(const.LANGUAGES)
    assert titles["en"] == "Cars"
    assert i18n.all_strings("missing") == {}
    i18n.preload()
