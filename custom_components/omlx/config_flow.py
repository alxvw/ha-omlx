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
    MAX_TCP_PORT,
    MIN_TCP_PORT,
)
from .coordinator import (
    _Connection,
    async_fetch_stats,
    normalize_host_settings,
)

_LOGGER = logging.getLogger(__name__)

DATA_SCHEMA_DICT: dict[Any, Any] = {
    vol.Required(CONF_HOST, default=DEFAULT_HOST): vol.All(str, vol.Length(min=1)),
    vol.Required(CONF_PORT, default=DEFAULT_PORT): vol.All(
        vol.Coerce(int), vol.Range(min=MIN_TCP_PORT, max=MAX_TCP_PORT)
    ),
    vol.Optional(CONF_API_KEY, default=""): TextSelector(
        TextSelectorConfig(type=TextSelectorType.PASSWORD)
    ),
    vol.Optional(CONF_USE_HTTPS, default=False): BooleanSelector(),
    vol.Optional(CONF_VERIFY_SSL, default=True): BooleanSelector(),
    vol.Optional(CONF_CHAT_MODEL, default=""): str,
}
DATA_SCHEMA = vol.Schema(DATA_SCHEMA_DICT)
REAUTH_SCHEMA = vol.Schema(
    {
        key: value
        for key, value in DATA_SCHEMA_DICT.items()
        if getattr(key, "schema", key) != CONF_CHAT_MODEL
    }
)


def _connection_from_input(
    user_input: dict[str, Any], port_baseline: Any = DEFAULT_PORT
) -> _Connection:
    """Extract validated connection settings from submitted form data."""
    raw_host = str(user_input[CONF_HOST]).strip()
    host, port, use_https = normalize_host_settings(
        raw_host,
        user_input[CONF_PORT],
        bool(user_input.get(CONF_USE_HTTPS, False)),
        port_baseline,
    )
    return _Connection(
        host=host,
        port=port,
        api_key=str(user_input.get(CONF_API_KEY, "")).strip(),
        use_https=use_https,
        verify_ssl=bool(user_input.get(CONF_VERIFY_SSL, True)),
        chat_model=str(user_input.get(CONF_CHAT_MODEL, "") or "").strip(),
    )


def _entry_data(connection: _Connection) -> dict[str, Any]:
    """Build the config entry data dict stored for a connection."""
    return {
        CONF_HOST: connection.host,
        CONF_PORT: connection.port,
        CONF_API_KEY: connection.api_key,
        CONF_USE_HTTPS: connection.use_https,
        CONF_VERIFY_SSL: connection.verify_ssl,
        CONF_CHAT_MODEL: connection.chat_model,
    }


def _suggested_data(entry: ConfigEntry) -> dict[str, Any]:
    """Form suggestions from the stored entry (options chat model wins)."""
    host, port, use_https = normalize_host_settings(
        entry.data[CONF_HOST],
        entry.data[CONF_PORT],
        bool(entry.data.get(CONF_USE_HTTPS, False)),
    )
    return _entry_data(
        _Connection(
            host=host,
            port=port,
            api_key=entry.data.get(CONF_API_KEY, ""),
            use_https=use_https,
            verify_ssl=bool(entry.data.get(CONF_VERIFY_SSL, True)),
            chat_model=str(
                entry.options.get(
                    CONF_CHAT_MODEL, entry.data.get(CONF_CHAT_MODEL, "")
                )
                or ""
            ).strip(),
        )
    )


async def _async_validate(hass: HomeAssistant, connection: _Connection) -> str | None:
    """Return a translation error key, or None when the server answers."""
    try:
        await async_fetch_stats(hass, connection)
    except aiohttp.ClientResponseError as err:
        return "invalid_auth" if err.status in (401, 403) else "cannot_connect"
    except (
        aiohttp.ClientError,
        TimeoutError,
        TypeError,
        ValueError,
        RecursionError,
    ) as err:
        _LOGGER.debug(
            "Cannot connect to oMLX at %s:%s: %s",
            connection.host,
            connection.port,
            err,
        )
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
        """Handle the initial setup form."""
        errors: dict[str, str] = {}

        if user_input is not None:
            connection = _connection_from_input(user_input)
            host, port = connection.host, connection.port

            if not host:
                errors["base"] = "invalid_host"
            else:
                await self.async_set_unique_id(f"{host}:{port}")
                self._abort_if_unique_id_configured()
                if error := await _async_validate(
                    self.hass, connection
                ):
                    errors["base"] = error
                    user_input = _entry_data(connection)
                else:
                    return self.async_create_entry(
                        title=f"{host}:{port}",
                        data=_entry_data(connection),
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
        """Handle reconfiguration of an existing entry."""
        entry = self._get_entry()
        if entry is None:
            return self.async_abort(reason="reconfigure_failed")

        errors: dict[str, str] = {}
        suggested = _suggested_data(entry)

        # HA versions differ on the first call: older ones pass the entry
        # data as user_input, newer ones pass None. Only treat user_input
        # as a submission once the form has been shown.
        form_shown = getattr(self, "_reconfigure_form_shown", False)
        if user_input is not None and form_shown:
            port_baseline = suggested.get(CONF_PORT, DEFAULT_PORT)
            suggested = user_input
            connection = _connection_from_input(user_input, port_baseline)
            host, port = connection.host, connection.port

            if not host:
                errors["base"] = "invalid_host"
            else:
                existing = self.hass.config_entries.async_entry_for_domain_unique_id(
                    DOMAIN, f"{host}:{port}"
                )
                if existing is not None and existing.entry_id != entry.entry_id:
                    return self.async_abort(reason="already_configured")
                if error := await _async_validate(
                    self.hass, connection
                ):
                    errors["base"] = error
                    suggested = _entry_data(connection)
                else:
                    return self.async_update_reload_and_abort(
                        entry,
                        unique_id=f"{host}:{port}",
                        title=f"{host}:{port}",
                        data=_entry_data(connection),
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
        suggested = {**_suggested_data(entry), CONF_API_KEY: ""}

        if user_input is not None:
            port_baseline = suggested.get(CONF_PORT, DEFAULT_PORT)
            suggested = {**user_input, CONF_API_KEY: ""}
            # Chat model is managed via Reconfigure/options; reauth keeps it.
            reauth_input = {
                **user_input,
                CONF_CHAT_MODEL: entry.data.get(CONF_CHAT_MODEL, ""),
            }
            connection = _connection_from_input(reauth_input, port_baseline)
            host, port = connection.host, connection.port

            if not host:
                errors["base"] = "invalid_host"
            else:
                existing = self.hass.config_entries.async_entry_for_domain_unique_id(
                    DOMAIN, f"{host}:{port}"
                )
                if existing is not None and existing.entry_id != entry.entry_id:
                    return self.async_abort(reason="already_configured")
                if error := await _async_validate(
                    self.hass, connection
                ):
                    errors["base"] = error
                    suggested = {
                        **_entry_data(connection),
                        CONF_API_KEY: "",
                    }
                else:
                    return self.async_update_reload_and_abort(
                        entry,
                        unique_id=f"{host}:{port}",
                        title=f"{host}:{port}",
                        data=_entry_data(connection),
                        reason="reauth_successful",
                    )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=self.add_suggested_values_to_schema(REAUTH_SCHEMA, suggested),
            errors=errors,
        )
