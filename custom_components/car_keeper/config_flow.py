"""The config flow of Car Keeper.

Car Keeper has 1 config entry, with no data and no options. The flow checks Home
Keeper. If Home Keeper is not installed, not set up or too old, the flow stops with the
reason and a link. Else it adds the entry and asks no question: the distance unit of a
new car starts from the unit system of Home Assistant, and the settings of the Cars tab
change it (``store``).
"""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from .const import DOMAIN, NAME
from .home_keeper import async_check, placeholders


class CarKeeperConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add the 1 config entry of Car Keeper."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Check Home Keeper and add the entry."""
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        if (reason := await async_check(self.hass)) is not None:
            return self.async_abort(
                reason=reason, description_placeholders=placeholders(reason)
            )
        return self.async_create_entry(title=NAME, data={})
