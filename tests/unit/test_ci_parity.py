"""The marker check of the shared rules (``ci/parity.py``).

The repository passes it. Each kind of drift fails it, with 1 line that names the
problem. The drift cases run against a small copy of the layout in a temporary folder.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = ROOT / "ci" / "parity.py"


def _load():
    spec = importlib.util.spec_from_file_location("ci_parity", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


parity = _load()

PY = "custom_components/car_keeper/units.py"
TS = "custom_components/car_keeper/frontend/src/units.ts"
PYTEST = "tests/unit/test_units.py"
VITEST = "custom_components/car_keeper/frontend/test/shared-corpus.test.js"

GOOD_PY = "# parity: units.convert\ndef convert(value, a, b):\n    return value\n"
GOOD_TS = (
    "// parity: units.convert\n/** Doc. */\n"
    "export function convert(v: number): number {\n  return v;\n}\n"
)


def _tree(
    tmp_path: Path,
    py=GOOD_PY,
    ts=GOOD_TS,
    pytest="u.convert(1)",
    vitest="convert(1)",
    functions=(("convert", "convert"),),
) -> Path:
    files = {PY: py, TS: ts, PYTEST: pytest, VITEST: vitest}
    for rel, text in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    registry = {
        "rules": [
            {
                "name": "units",
                "python": PY,
                "typescript": TS,
                "pytest": PYTEST,
                "vitest": VITEST,
                "functions": [list(f) for f in functions],
            }
        ]
    }
    reg = tmp_path / parity.REGISTRY
    reg.parent.mkdir(parents=True, exist_ok=True)
    reg.write_text(json.dumps(registry))
    return tmp_path


@pytest.mark.skipif(
    "mutants" in ROOT.parts,
    reason="the source in the mutants/ copy of mutmut holds mutated code",
)
def test_the_repository_is_marked_on_both_sides() -> None:
    assert parity.check() == []


def test_a_good_tree_passes(tmp_path: Path) -> None:
    assert parity.check(_tree(tmp_path)) == []


def test_a_missing_marker_fails(tmp_path: Path) -> None:
    root = _tree(
        tmp_path, ts="export function convert(v: number): number {\n  return v;\n}\n"
    )
    assert parity.check(root) == ["units.convert: 0 TypeScript markers, expected 1"]


def test_a_second_marker_fails(tmp_path: Path) -> None:
    root = _tree(
        tmp_path, py=GOOD_PY + "\n# parity: units.convert\ndef convert(v):\n    pass\n"
    )
    assert parity.check(root) == ["units.convert: 2 Python markers, expected 1"]


def test_2_typescript_markers_in_a_row_fail(tmp_path: Path) -> None:
    ts = "// parity: units.convert\n" + GOOD_TS
    assert parity.check(_tree(tmp_path, ts=ts)) == [
        f"{TS}:1: the units.convert marker must sit above {TS}::convert",
        "units.convert: 2 TypeScript markers, expected 1",
    ]


def test_a_marker_above_the_wrong_function_fails(tmp_path: Path) -> None:
    root = _tree(
        tmp_path,
        py=(
            "# parity: units.convert\ndef other():\n    pass\n\n"
            "def convert(v):\n    pass\n"
        ),
    )
    assert parity.check(root) == [
        f"{PY}:1: the units.convert marker must sit above {PY}::convert"
    ]


def test_an_unknown_marker_fails(tmp_path: Path) -> None:
    root = _tree(
        tmp_path, py=GOOD_PY + "# parity: units.round_x\ndef round_x(v):\n    pass\n"
    )
    assert parity.check(root) == [
        f"{PY}:4: marker for 'units.round_x', which {parity.REGISTRY} does not list"
    ]


def test_a_function_that_the_file_does_not_define_fails(tmp_path: Path) -> None:
    root = _tree(tmp_path, functions=(("convert", "convert"), ("group", "group")))
    assert parity.check(root) == [
        f"units.group: {PY} does not define group",
        f"units.group: {TS} does not define group",
        f"units.group: {VITEST} does not call group",
        f"units.group: {PYTEST} does not call group",
        "units.group: 0 Python markers, expected 1",
        "units.group: 0 TypeScript markers, expected 1",
    ]


def test_a_pair_that_the_corpus_does_not_test_fails(tmp_path: Path) -> None:
    root = _tree(tmp_path, vitest="other(1)", pytest="u.other(1)")
    assert parity.check(root) == [
        f"units.convert: {VITEST} does not call convert",
        f"units.convert: {PYTEST} does not call convert",
    ]


def test_a_name_that_the_pytest_file_imports_but_does_not_call_fails(
    tmp_path: Path,
) -> None:
    root = _tree(tmp_path, pytest="from units import convert\n")
    assert parity.check(root) == [f"units.convert: {PYTEST} does not call convert"]


def test_a_plain_comment_between_a_marker_and_its_definition_fails(
    tmp_path: Path,
) -> None:
    ts = "// parity: units.convert\n// A note.\nexport function convert() {}\n"
    assert parity.check(_tree(tmp_path, ts=ts)) == [
        f"{TS}:1: the units.convert marker must sit above {TS}::convert"
    ]


def test_a_rule_with_no_functions_fails(tmp_path: Path) -> None:
    root = _tree(tmp_path, functions=())
    errors = parity.check(root)
    assert errors[0] == "units: the rule lists no functions"


def test_a_bad_pair_and_a_repeated_pair_fail(tmp_path: Path) -> None:
    root = _tree(
        tmp_path, functions=(("convert", "convert"), ("convert", "convert"), ("x",))
    )
    assert parity.check(root) == [
        "units.convert: registered 2 times",
        "units: each function is [python_name, typescript_name]",
    ]


def test_main_reports_and_fails(tmp_path: Path, capsys, monkeypatch) -> None:
    monkeypatch.setattr(
        parity, "ROOT", _tree(tmp_path, ts="export function convert() {}\n")
    )
    monkeypatch.setattr(parity.check, "__defaults__", (parity.ROOT,))
    assert parity.main(["check"]) == 1
    out = capsys.readouterr()
    assert "0 TypeScript markers" in out.out
    assert "1 problem(s)." in out.err
