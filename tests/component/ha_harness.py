"""The names that the component tier imports from the Home Assistant test harness.

The oldest Home Assistant lane (ci/oldest-ha.env) runs the community package, because
pytest-homeassistant has no release for a Home Assistant before 2026.11.
"""

try:
    from pytest_homeassistant.common import MockConfigEntry
except ModuleNotFoundError:
    from pytest_homeassistant_custom_component.common import MockConfigEntry

__all__ = ["MockConfigEntry"]
