"""The lists of choices that are in more than 1 file.

``models`` and ``templates`` own the lists. ``services.yaml`` and the tab each have a
copy, because Home Assistant and the bundle cannot read Python. These tests compare
the copies, so a new fuel or a new starter job cannot be in only 1 of them.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import ex.const as c
import ex.models as m
import ex.readings as r
import ex.templates as t
import pytest
import yaml

_COMPONENT = Path(m.__file__).parent
_VIEWS = _COMPONENT / "frontend" / "src" / "views.ts"
#: The translation key of a select in ``services.yaml``, and its list.
LISTS = {
    "fuel": m.FUELS,
    "unit": c.UNITS,
    "kind": m.ITEM_KINDS,
    "odometer_source": r.SOURCES,
    "template": tuple(x.id for x in t.TEMPLATES),
}


def _selects() -> list[tuple[str, str, list[str]]]:
    services = yaml.safe_load((_COMPONENT / "services.yaml").read_text("utf-8"))
    out = []
    for name, service in services.items():
        for field, spec in ((service or {}).get("fields") or {}).items():
            select = (spec.get("selector") or {}).get("select")
            if select:
                out.append(
                    (f"{name}.{field}", select["translation_key"], select["options"])
                )
    return out


def test_each_select_has_the_list_of_the_backend() -> None:
    selects = _selects()
    assert {key for _, key, _ in selects} == set(LISTS)
    fuels = [path for path, key, _ in selects if key == "fuel"]
    assert fuels == ["add_car.fuel", "update_car.fuel"]
    for path, key, options in selects:
        assert tuple(options) == tuple(LISTS[key]), path


def test_each_choice_has_a_text() -> None:
    strings = json.loads((_COMPONENT / "strings.json").read_text("utf-8"))
    for key, choices in LISTS.items():
        assert set(strings["selector"][key]["options"]) == set(choices), key


@pytest.mark.skipif(not _VIEWS.exists(), reason="mutants/ has no frontend source")
def test_the_tab_has_the_same_fuels() -> None:
    source = _VIEWS.read_text("utf-8")
    found = re.search(r"const FUELS = \[([^\]]*)\]", source)
    assert found, "views.ts has no FUELS list"
    assert tuple(re.findall(r"'(\w+)'", found[1])) == m.FUELS
