"""Options flow for BLE fallback settings."""

from __future__ import annotations

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResult

from .const import CONF_BLE_FALLBACK_MAC, CONF_BLE_PREFER


class GoveeOptionsFlow(config_entries.OptionsFlow):
    """Handle Govee light local options."""

    async def async_step_init(
        self, user_input: dict | None = None
    ) -> FlowResult:
        """Manage BLE fallback options."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_BLE_FALLBACK_MAC,
                    default=self.config_entry.options.get(CONF_BLE_FALLBACK_MAC, ""),
                ): str,
                vol.Optional(
                    CONF_BLE_PREFER,
                    default=self.config_entry.options.get(CONF_BLE_PREFER, False),
                ): bool,
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)