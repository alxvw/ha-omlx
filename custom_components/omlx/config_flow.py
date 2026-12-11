"""Config flow for the oMLX integration."""

from __future__ import annotations

import logging
from typing import Any

import aiohttp
import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult
from homeassistant.core import HomeAssistant
from homeassistant.helpers.selector import (
    BooleanSelector,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    CONF_API_KEY,
    CONF_CHAT_MODEL,
    CONF_HOST,
    CONF_PORT,
    CONF_USE_HTTPS,
    CONF_VERIFY_SSL,
    DEFAULT_HOST,
    DEFAULT_PORT,
    DOMAIN,
)
from .coordinator import async_fetch_stats, parse_host_port

_LOGGER = logging.getLogger(__name__)

DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST, default=DEFAULT_HOST): vol.All(str, vol.Length(min=1)),
        vol.Required(CONF_PORT, default=DEFAULT_PORT): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=65535)
        ),
        vol.Optional(CONF_API_KEY, default=""): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        ),
        vol.Optional(CONF_USE_HTTPS, default=False): BooleanSelector(),
        vol.Optional(CONF_VERIFY_SSL, default=True): BooleanSelector(),
        vol.Optional(CONF_CHAT_MODEL, default=""): str,
    }
)


def _connection_from_input(
    user_input: dict[str, Any],
) -> tuple[str, int, str, bool, bool, str]:
    """Extract validated connection settings from submitted form data."""
    host, url_port = parse_host_port(user_input[CONF_HOST])
    port = user_input[CONF_PORT]
    if url_port is not None and port == DEFAULT_PORT:
        port = url_port
    return (
        host,
        port,
        str(user_input.get(CONF_API_KEY, "")).strip(),
        bool(user_input.get(CONF_USE_HTTPS, False)),
        bool(user_input.get(CONF_VERIFY_SSL, True)),
        str(user_input.get(CONF_CHAT_MODEL, "") or "").strip(),
    )


def _entry_data(
    host: str,
    port: int,
    api_key: str,
    use_https: bool,
    verify_ssl: bool,
    chat_model: str,
) -> dict[str, Any]:
    """Build the config entry data dict stored for a connection."""
    return {
        CONF_HOST: host,
        CONF_PORT: port,
        CONF_API_KEY: api_key,
        CONF_USE_HTTPS: use_https,
        CONF_VERIFY_SSL: verify_ssl,
        CONF_CHAT_MODEL: chat_model,
    }


async def _async_validate(
    hass: HomeAssistant,
    host: str,
    port: int,
    api_key: str,
    use_https: bool = False,
    verify_ssl: bool = True,
) -> str | None:
    """Return a translation error key, or None when the server answers."""
    try:
        await async_fetch_stats(
            hass, host, port, api_key, use_https=use_https, verify_ssl=verify_ssl
        )
    except aiohttp.ClientResponseError as err:
        return "invalid_auth" if err.status in (401, 403) else "cannot_connect"
    except (aiohttp.ClientError, TimeoutError, TypeError, ValueError) as err:
        _LOGGER.debug("Cannot connect to oMLX at %s:%s: %s", host, port, err)
        return "cannot_connect"
    return None


class OMLXConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for oMLX."""

    VERSION = 1

    def _get_entry(self) -> ConfigEntry | None:
        """Return the config entry this flow was started for, if any."""
        return self.hass.config_entries.async_get_entry(
            self.context.get("entry_id", "")
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            (
                host,
                port,
                api_key,
                use_https,
                verify_ssl,
                chat_model,
            ) = _connection_from_input(user_input)

            if not host:
                errors["base"] = "invalid_host"
            else:
                await self.async_set_unique_id(f"{host}:{port}")
                self._abort_if_unique_id_configured()
                if error := await _async_validate(
                    self.hass, host, port, api_key, use_https, verify_ssl
                ):
                    errors["base"] = error
                else:
                    return self.async_create_entry(
                        title=f"{host}:{port}",
                        data=_entry_data(
                            host, port, api_key, use_https, verify_ssl, chat_model
                        ),
                    )

        schema = (
            self.add_suggested_values_to_schema(DATA_SCHEMA, user_input)
            if user_input is not None
            else DATA_SCHEMA
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_entry()
        if entry is None:
            return self.async_abort(reason="reconfigure_failed")

        errors: dict[str, str] = {}
        suggested = _entry_data(
            entry.data[CONF_HOST],
            entry.data[CONF_PORT],
            entry.data.get(CONF_API_KEY, ""),
            bool(entry.data.get(CONF_USE_HTTPS, False)),
            bool(entry.data.get(CONF_VERIFY_SSL, True)),
            str(
                entry.options.get(
                    CONF_CHAT_MODEL, entry.data.get(CONF_CHAT_MODEL, "")
                )
                or ""
            ),
        )

        # HA versions differ on the first call: older ones pass the entry
        # data as user_input, newer ones pass None. Only treat user_input
        # as a submission once the form has been shown.
        form_shown = getattr(self, "_reconfigure_form_shown", False)
        if user_input is not None and form_shown:
            suggested = user_input
            (
                host,
                port,
                api_key,
                use_https,
                verify_ssl,
                chat_model,
            ) = _connection_from_input(user_input)

            if not host:
                errors["base"] = "invalid_host"
            else:
                existing = self.hass.config_entries.async_entry_for_domain_unique_id(
                    DOMAIN, f"{host}:{port}"
                )
                if existing is not None and existing.entry_id != entry.entry_id:
                    return self.async_abort(reason="already_configured")
                if error := await _async_validate(
                    self.hass, host, port, api_key, use_https, verify_ssl
                ):
                    errors["base"] = error
                else:
                    return self.async_update_reload_and_abort(
                        entry,
                        unique_id=f"{host}:{port}",
                        title=f"{host}:{port}",
                        data=_entry_data(
                            host, port, api_key, use_https, verify_ssl, chat_model
                        ),
                        options={
                            key: value
                            for key, value in entry.options.items()
                            if key != CONF_CHAT_MODEL
                        },
                        reason="reconfigure_successful",
                    )

        self._reconfigure_form_shown = True
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(DATA_SCHEMA, suggested),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: dict[str, Any]
    ) -> ConfigFlowResult:
        """Handle reauthentication with the stored credentials."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for updated credentials after an authentication failure."""
        entry = self._get_entry()
        if entry is None:
            return self.async_abort(reason="reauth_failed")

        errors: dict[str, str] = {}
        suggested = _entry_data(
            entry.data[CONF_HOST],
            entry.data[CONF_PORT],
            entry.data.get(CONF_API_KEY, ""),
            bool(entry.data.get(CONF_USE_HTTPS, False)),
            bool(entry.data.get(CONF_VERIFY_SSL, True)),
            str(
                entry.options.get(
                    CONF_CHAT_MODEL, entry.data.get(CONF_CHAT_MODEL, "")
                )
                or ""
            ),
        )

        if user_input is not None:
            suggested = user_input
            (
                host,
                port,
                api_key,
                use_https,
                verify_ssl,
                chat_model,
            ) = _connection_from_input(user_input)

            if not host:
                errors["base"] = "invalid_host"
            else:
                existing = self.hass.config_entries.async_entry_for_domain_unique_id(
                    DOMAIN, f"{host}:{port}"
                )
                if existing is not None and existing.entry_id != entry.entry_id:
                    return self.async_abort(reason="already_configured")
                if error := await _async_validate(
                    self.hass, host, port, api_key, use_https, verify_ssl
                ):
                    errors["base"] = error
                else:
                    return self.async_update_reload_and_abort(
                        entry,
                        unique_id=f"{host}:{port}",
                        title=f"{host}:{port}",
                        data=_entry_data(
                            host, port, api_key, use_https, verify_ssl, chat_model
                        ),
                    )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=self.add_suggested_values_to_schema(DATA_SCHEMA, suggested),
            errors=errors,
        )
