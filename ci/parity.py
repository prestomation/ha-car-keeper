#!/usr/bin/env python3
"""Check the markers of the rules that Python and TypeScript share.

``tests/fixtures/shared/registry.json`` lists each shared rule with its Python file, its
TypeScript file and its golden corpus. ``functions`` lists each pair of functions of
the rule as ``[python_name, typescript_name]``. Each side carries a marker comment just
above its definition: ``# parity: <rule>.<python_name>`` in Python and
``// parity: <rule>.<python_name>`` in TypeScript.

``python3 ci/parity.py check`` fails when:

* a registered file does not define a registered function;
* a marker names a pair that the registry does not list, or sits above the wrong
  definition or in the wrong file;
* a registered pair has no marker, or more than 1, on either side. A pair marked on 1
  side only is a twin that nothing holds to the other;
* the vitest file of a rule does not call the TypeScript function, or the pytest file
  does not call the Python function. Then the corpus does not test that pair.

A definition is 1 line that starts with ``def <name>`` in Python, or with ``function``,
``const`` or ``let`` and the name in TypeScript, with an optional ``export`` or
``async``. Between a marker and its definition, only a decorator in Python and a doc
comment (``/**``, ``*``, ``*/``) in TypeScript can stand.

It reads files only and needs the standard library only. The same check runs in
``tests/unit/test_ci_parity.py`` and in the ``docs-audit`` job of ``lint.yml``.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REGISTRY = "tests/fixtures/shared/registry.json"
PY_DIR = "custom_components/car_keeper"
TS_DIR = "custom_components/car_keeper/frontend/src"

_PY_MARK = re.compile(r"^#\s*parity:\s*(\S+)\s*$")
_TS_MARK = re.compile(r"^//\s*parity:\s*(\S+)\s*$")


def _py_defines(line: str, name: str) -> bool:
    return re.match(rf"(async\s+)?def\s+{re.escape(name)}\b", line) is not None


def _ts_defines(line: str, name: str) -> bool:
    pattern = rf"(export\s+)?(async\s+)?(function|const|let)\s+{re.escape(name)}\b"
    return re.match(pattern, line) is not None


def _is_lead_in(line: str, python: bool) -> bool:
    """A line that may stand between a marker and its definition."""
    text = line.strip()
    if python:
        return text.startswith("@")
    return text.startswith(("/**", "*"))


def _markers(path: Path, python: bool) -> list[tuple[str, int, str | None]]:
    """Each marker in *path*: its id, its line number and the next code line."""
    lines = path.read_text(encoding="utf-8").splitlines()
    mark = _PY_MARK if python else _TS_MARK
    found = []
    for index, line in enumerate(lines):
        match = mark.match(line.strip())
        if not match:
            continue
        nxt = index + 1
        while nxt < len(lines) and _is_lead_in(lines[nxt], python):
            nxt += 1
        found.append(
            (match.group(1), index + 1, lines[nxt] if nxt < len(lines) else None)
        )
    return found


def _source_files(root: Path) -> list[tuple[Path, bool]]:
    py = sorted((root / PY_DIR).rglob("*.py"))
    ts = sorted((root / TS_DIR).rglob("*.ts"))
    return [(p, True) for p in py] + [(p, False) for p in ts]


def check(root: Path = ROOT) -> list[str]:
    """Return 1 line for each problem. An empty list means the markers hold."""
    errors: list[str] = []
    try:
        registry = json.loads((root / REGISTRY).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as err:
        return [f"cannot read {REGISTRY}: {err}"]

    # marker id -> (python file, python name, typescript file, typescript name)
    pairs: dict[str, tuple[str, str, str, str]] = {}
    for rule in registry.get("rules") or []:
        name = rule.get("name", "")
        functions = rule.get("functions")
        if not isinstance(functions, list) or not functions:
            errors.append(f"{name}: the rule lists no functions")
            continue
        py_rel, ts_rel = rule.get("python", ""), rule.get("typescript", "")
        texts = {}
        for rel in (py_rel, ts_rel, rule.get("pytest", ""), rule.get("vitest", "")):
            path = root / rel
            texts[rel] = path.read_text(encoding="utf-8") if path.is_file() else None
            if texts[rel] is None:
                errors.append(f"{name}: {rel} does not exist")
        for pair in functions:
            if not (isinstance(pair, list) and len(pair) == 2 and all(pair)):
                errors.append(
                    f"{name}: each function is [python_name, typescript_name]"
                )
                continue
            py_name, ts_name = pair
            marker = f"{name}.{py_name}"
            if marker in pairs:
                errors.append(f"{marker}: registered 2 times")
                continue
            pairs[marker] = (py_rel, py_name, ts_rel, ts_name)
            for rel, fn, defines in (
                (py_rel, py_name, _py_defines),
                (ts_rel, ts_name, _ts_defines),
            ):
                text = texts.get(rel)
                if text is not None and not any(
                    defines(line, fn) for line in text.splitlines()
                ):
                    errors.append(f"{marker}: {rel} does not define {fn}")
            vitest = texts.get(rule.get("vitest", ""))
            if vitest is not None and not re.search(
                rf"\b{re.escape(ts_name)}\(", vitest
            ):
                errors.append(f"{marker}: {rule['vitest']} does not call {ts_name}")
            pytest_text = texts.get(rule.get("pytest", ""))
            if pytest_text is not None and not re.search(
                rf"\b{re.escape(py_name)}\(", pytest_text
            ):
                errors.append(f"{marker}: {rule['pytest']} does not call {py_name}")

    seen: dict[tuple[str, bool], int] = {}
    for path, python in _source_files(root):
        rel = path.relative_to(root).as_posix()
        for marker, line_no, code in _markers(path, python):
            where = f"{rel}:{line_no}"
            pair = pairs.get(marker)
            if pair is None:
                errors.append(
                    f"{where}: marker for {marker!r}, which {REGISTRY} does not list"
                )
                continue
            seen[(marker, python)] = seen.get((marker, python), 0) + 1
            want_rel, fn = (pair[0], pair[1]) if python else (pair[2], pair[3])
            defines = _py_defines if python else _ts_defines
            if rel != want_rel or code is None or not defines(code, fn):
                errors.append(
                    f"{where}: the {marker} marker must sit above {want_rel}::{fn}"
                )

    for marker in pairs:
        for python, label in ((True, "Python"), (False, "TypeScript")):
            count = seen.get((marker, python), 0)
            if count != 1:
                errors.append(f"{marker}: {count} {label} markers, expected 1")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["check"])
    parser.parse_args(argv)
    errors = check()
    for line in errors:
        print(line)
    if errors:
        print(f"{len(errors)} problem(s).", file=sys.stderr)
        return 1
    print("The shared rules are marked on both sides.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
