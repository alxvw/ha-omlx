"""Config flow for the oMLX integration."""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlsplit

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
    CONF_HOST,
    CONF_PORT,
    CONF_USE_HTTPS,
    CONF_VERIFY_SSL,
    DEFAULT_HOST,
    DEFAULT_PORT,
    DOMAIN,
)
from .coordinator import async_fetch_stats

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
    }
)


def parse_host_port(value: str) -> tuple[str, int | None]:
    """Split a pasted host, host:port, or URL into (host, port or None)."""
    value = str(value).strip()
    if "://" in value:
        parsed = urlsplit(value)
        try:
            return parsed.hostname or "", parsed.port
        except ValueError:
            return parsed.hostname or "", None

    value = value.split("/", 1)[0]
    if value.startswith("[") and "]" in value:
        host, _, rest = value[1:].partition("]")
        port = rest[1:] if rest.startswith(":") else ""
        return host, int(port) if port.isdigit() else None
    if value.count(":") == 1:
        host, _, port = value.partition(":")
        if port.isdigit() and host:
            return host, int(port)
    return value, None


def normalize_host(value: str) -> str:
    """Accept a host name, IP or pasted URL and return just the host."""
    return parse_host_port(value)[0]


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
            host, url_port = parse_host_port(user_input[CONF_HOST])
            port = user_input[CONF_PORT]
            if url_port is not None and port == DEFAULT_PORT:
                port = url_port
            api_key = str(user_input.get(CONF_API_KEY, "")).strip()
            use_https = bool(user_input.get(CONF_USE_HTTPS, False))
            verify_ssl = bool(user_input.get(CONF_VERIFY_SSL, True))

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
                        data={
                            CONF_HOST: host,
                            CONF_PORT: port,
                            CONF_API_KEY: api_key,
                            CONF_USE_HTTPS: use_https,
                            CONF_VERIFY_SSL: verify_ssl,
                        },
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
        suggested: dict[str, Any] = {
            CONF_HOST: entry.data[CONF_HOST],
            CONF_PORT: entry.data[CONF_PORT],
            CONF_API_KEY: entry.data.get(CONF_API_KEY, ""),
            CONF_USE_HTTPS: entry.data.get(CONF_USE_HTTPS, False),
            CONF_VERIFY_SSL: entry.data.get(CONF_VERIFY_SSL, True),
        }

        # HA versions differ on the first call: older ones pass the entry
        # data as user_input, newer ones pass None. Only treat user_input
        # as a submission once the form has been shown.
        form_shown = getattr(self, "_reconfigure_form_shown", False)
        if user_input is not None and form_shown:
            suggested = user_input
            host, url_port = parse_host_port(user_input[CONF_HOST])
            port = user_input[CONF_PORT]
            if url_port is not None and port == DEFAULT_PORT:
                port = url_port
            api_key = str(user_input.get(CONF_API_KEY, "")).strip()
            use_https = bool(user_input.get(CONF_USE_HTTPS, False))
            verify_ssl = bool(user_input.get(CONF_VERIFY_SSL, True))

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
                        data={
                            CONF_HOST: host,
                            CONF_PORT: port,
                            CONF_API_KEY: api_key,
                            CONF_USE_HTTPS: use_https,
                            CONF_VERIFY_SSL: verify_ssl,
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
        suggested: dict[str, Any] = {
            CONF_HOST: entry.data[CONF_HOST],
            CONF_PORT: entry.data[CONF_PORT],
            CONF_API_KEY: entry.data.get(CONF_API_KEY, ""),
            CONF_USE_HTTPS: entry.data.get(CONF_USE_HTTPS, False),
            CONF_VERIFY_SSL: entry.data.get(CONF_VERIFY_SSL, True),
        }

        if user_input is not None:
            suggested = user_input
            host, url_port = parse_host_port(user_input[CONF_HOST])
            port = user_input[CONF_PORT]
            if url_port is not None and port == DEFAULT_PORT:
                port = url_port
            api_key = str(user_input.get(CONF_API_KEY, "")).strip()
            use_https = bool(user_input.get(CONF_USE_HTTPS, False))
            verify_ssl = bool(user_input.get(CONF_VERIFY_SSL, True))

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
                        data={
                            CONF_HOST: host,
                            CONF_PORT: port,
                            CONF_API_KEY: api_key,
                            CONF_USE_HTTPS: use_https,
                            CONF_VERIFY_SSL: verify_ssl,
                        },
                    )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=self.add_suggested_values_to_schema(DATA_SCHEMA, suggested),
            errors=errors,
        )
