"""Config flow for the oMLX integration."""

from __future__ import annotations

import logging
from typing import Any

import aiohttp
import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from .const import CONF_API_KEY, CONF_HOST, CONF_PORT, DEFAULT_HOST, DEFAULT_PORT, DOMAIN
from .coordinator import async_fetch_stats

_LOGGER = logging.getLogger(__name__)

DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST, default=DEFAULT_HOST): vol.All(str, vol.Length(min=1)),
        vol.Required(CONF_PORT, default=DEFAULT_PORT): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=65535)
        ),
        vol.Optional(CONF_API_KEY, default=""): str,
    }
)


class OMLXConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for oMLX."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            port = user_input[CONF_PORT]
            api_key = user_input.get(CONF_API_KEY, "").strip()

            if not host:
                errors["base"] = "invalid_host"
            else:
                await self.async_set_unique_id(f"{host}:{port}")
                self._abort_if_unique_id_configured()

                try:
                    await async_fetch_stats(self.hass, host, port, api_key)
                except (aiohttp.ClientError, TimeoutError, ValueError) as err:
                    _LOGGER.debug("Cannot connect to oMLX at %s:%s: %s", host, port, err)
                    errors["base"] = "cannot_connect"
                else:
                    return self.async_create_entry(
                        title=f"{host}:{port}",
                        data={
                            CONF_HOST: host,
                            CONF_PORT: port,
                            CONF_API_KEY: api_key,
                        },
                    )

        return self.async_show_form(
            step_id="user", data_schema=DATA_SCHEMA, errors=errors
        )
