"""``ci/ha-start.sh`` against a fake ``docker`` and a fake ``curl``.

The script pulls the image with retries, and waits for the HTTP API and for the log line
of a finished start. Each case runs the real script. No container starts.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "ci" / "ha-start.sh"

_DOCKER = """#!/usr/bin/env bash
echo "$*" >> "$CALLS"
case "$*" in
  *" pull "*)
    n=$(grep -c " pull " "$CALLS")
    [ "$n" -gt "$PULL_FAILS" ] ;;
  *" logs "*) cat "$LOG" ;;
esac
"""


def _run(tmp_path: Path, log: str, *, http: str = "401", pull_fails: int = 0, **env):
    tools = tmp_path / "bin"
    tools.mkdir()
    for name, text in (
        ("docker", _DOCKER),
        ("curl", '#!/usr/bin/env bash\nprintf %s "$HTTP"\n'),
        ("sleep", "#!/usr/bin/env bash\nexec /bin/sleep 0.05\n"),
    ):
        (tools / name).write_text(text)
        (tools / name).chmod(0o755)
    (tmp_path / "log").write_text(log)
    calls = tmp_path / "calls"
    done = subprocess.run(
        ["bash", str(SCRIPT)],
        capture_output=True,
        text=True,
        timeout=60,
        env={
            "PATH": f"{tools}:{os.environ['PATH']}",
            "CALLS": str(calls),
            "LOG": str(tmp_path / "log"),
            "HTTP": http,
            "PULL_FAILS": str(pull_fails),
            "HA_READY_TIMEOUT": "2",
            **env,
        },
    )
    return done, calls.read_text().splitlines()


def test_a_long_log_after_the_line_is_ready(tmp_path: Path) -> None:
    """The log is longer than a pipe holds, so an early end of a reader would show."""
    log = "Home Assistant initialized in 5.1s\n" + "a later record\n" * 50_000
    done, _calls = _run(tmp_path, log)
    assert done.returncode == 0, done.stderr[-300:]
    assert "Home Assistant is ready" in done.stdout


def test_the_http_api_alone_is_not_ready(tmp_path: Path) -> None:
    done, _calls = _run(tmp_path, "Setting up stage 2\n")
    assert done.returncode == 1
    assert "was not ready within 2s" in done.stderr
    assert "Setting up stage 2" in done.stdout


def test_the_log_line_alone_is_not_ready(tmp_path: Path) -> None:
    done, _calls = _run(tmp_path, "Home Assistant initialized\n", http="000")
    assert done.returncode == 1


def test_a_failed_pull_is_tried_again(tmp_path: Path) -> None:
    done, calls = _run(tmp_path, "Home Assistant initialized\n", pull_fails=2)
    assert done.returncode == 0
    assert sum(" pull " in call for call in calls) == 3


def test_the_pull_gives_up(tmp_path: Path) -> None:
    done, calls = _run(tmp_path, "", pull_fails=9, HA_PULL_TRIES="2")
    assert done.returncode == 1 and "failed 2 times" in done.stderr
    assert not any(" up " in call for call in calls)
