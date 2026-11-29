"""The Hypothesis profiles of the unit tier.

``CK_HYPOTHESIS_PROFILE`` picks 1 of 3 profiles:

- ``dev``: the default of a bare ``pytest`` run. A new random seed each run, so a local
  run can find a new defect. Hypothesis prints the blob of a failure to replay it.
- ``ci``: derandomized, with no example database. Each run checks the same cases, so a
  red CI run is the same red on a rerun and a green run does not depend on luck.
  ``ci/test-python-unit.sh`` exports it.
- ``mutmut``: derandomized, few examples, no shrink phase. A mutant that fails, fails
  fast, and the clean run of mutmut stays stable. ``ci/test-mutation-python.sh``
  exports it.

No profile has a deadline. A timing limit per example fails on a slow machine, not on a
wrong result. A test that sets ``max_examples`` keeps its own count in every profile.
"""

from __future__ import annotations

import os
from collections.abc import Mapping

from hypothesis import HealthCheck, Phase, settings

ENV = "CK_HYPOTHESIS_PROFILE"
DEFAULT = "dev"
PROFILES = ("dev", "ci", "mutmut")

settings.register_profile("dev", max_examples=100, deadline=None, print_blob=True)
settings.register_profile(
    "ci",
    max_examples=100,
    deadline=None,
    derandomize=True,
    database=None,
    print_blob=True,
)
settings.register_profile(
    "mutmut",
    max_examples=25,
    deadline=None,
    derandomize=True,
    database=None,
    phases=(Phase.explicit, Phase.reuse, Phase.generate),
    suppress_health_check=[
        HealthCheck.too_slow,
        HealthCheck.filter_too_much,
        HealthCheck.data_too_large,
    ],
)


def profile_name(environ: Mapping[str, str] = os.environ) -> str:
    """The profile that ``environ`` picks. An unknown name raises ``ValueError``."""
    name = environ.get(ENV, "") or DEFAULT
    if name not in PROFILES:
        raise ValueError(f"Unknown {ENV}: {name!r}. Use 1 of {', '.join(PROFILES)}.")
    return name


def load() -> str:
    """Load the profile of the environment and return its name."""
    name = profile_name()
    settings.load_profile(name)
    return name
