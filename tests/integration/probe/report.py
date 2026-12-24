"""Print the probe output, with the test that ran at each line.

python report.py <probe dir> <test times file>
"""

from __future__ import annotations

import re
import sys
from pathlib import Path


def main() -> None:
    out, times = Path(sys.argv[1]), Path(sys.argv[2])
    tests = [line.split(" ", 1) for line in times.read_text().splitlines()]
    first = float(tests[0][0])
    for path in sorted(out.glob("probe-*.txt")):
        lines = path.read_text().splitlines()
        if not any("STEP" in line or "GC" in line for line in lines):
            continue
        print(f"== {path.name}")
        test = ""
        for line in lines:
            if found := re.search(r"epoch=([0-9.]+)", line):
                at = float(found[1])
                ran = [name for start, name in tests if float(start) <= at]
                test = ran[-1] if ran else f"before the tests ({at - first:.1f} s)"
            head = line.startswith(("GC", "STEP", "MIDDLE", "NEAR"))
            print(f"[{test}] {line}" if head else f"    {line}")


main()
