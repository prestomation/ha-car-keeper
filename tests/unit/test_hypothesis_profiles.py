"""The Hypothesis profiles of the unit tier (``hypothesis_profiles.py``).

The conftest loads the profile that ``CK_HYPOTHESIS_PROFILE`` names before a test module
builds its ``settings``. These tests pin what each profile does, and that the loaded
profile is the profile that the environment names.
"""

from __future__ import annotations

import os

import hypothesis_profiles
import pytest
from asserts import raises_exactly
from hypothesis import Phase, settings
from stateful import STATEFUL


def test_the_default_profile_is_dev() -> None:
    assert hypothesis_profiles.profile_name({}) == "dev"
    assert hypothesis_profiles.profile_name({"CK_HYPOTHESIS_PROFILE": ""}) == "dev"


@pytest.mark.parametrize("name", hypothesis_profiles.PROFILES)
def test_each_profile_is_picked_by_name(name: str) -> None:
    assert hypothesis_profiles.profile_name({"CK_HYPOTHESIS_PROFILE": name}) == name


def test_an_unknown_profile_is_an_error() -> None:
    with raises_exactly(
        ValueError, "Unknown CK_HYPOTHESIS_PROFILE: 'fast'. Use 1 of dev, ci, mutmut."
    ):
        hypothesis_profiles.profile_name({"CK_HYPOTHESIS_PROFILE": "fast"})


def test_ci_is_derandomized_with_no_database() -> None:
    ci = settings.get_profile("ci")
    assert ci.derandomize is True
    assert ci.database is None
    assert ci.deadline is None
    assert ci.max_examples == 100


def test_dev_searches_with_a_new_seed() -> None:
    # Also on a CI runner, where Hypothesis loads its own derandomized `ci` profile.
    dev = settings.get_profile("dev")
    assert dev.derandomize is False
    assert dev.database is not None
    assert dev.deadline is None


def test_mutmut_is_short_and_does_not_shrink() -> None:
    mutmut = settings.get_profile("mutmut")
    assert mutmut.derandomize is True
    assert mutmut.database is None
    assert mutmut.max_examples < settings.get_profile("ci").max_examples
    assert Phase.shrink not in mutmut.phases


def test_the_loaded_profile_is_the_profile_of_the_environment() -> None:
    expected = settings.get_profile(hypothesis_profiles.profile_name(os.environ))
    assert settings.default.derandomize is expected.derandomize
    assert settings.default.database == expected.database


def test_the_stateful_settings_inherit_the_profile() -> None:
    # The stateful tests build their settings after the conftest loads the profile, so
    # a CI run of the state machines is derandomized too.
    assert STATEFUL.derandomize is settings.default.derandomize
    assert STATEFUL.deadline is None
