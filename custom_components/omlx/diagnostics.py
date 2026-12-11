"""Diagnostics support for the oMLX integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import CONF_API_KEY, DOMAIN

TO_REDACT = {CONF_API_KEY}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry.

    The API key is redacted; the stats payload contains no secrets.
    """
    coordinator = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    stats = (coordinator.data or {}) if coordinator is not None else {}
    return {
        "config_entry": async_redact_data(dict(entry.data), TO_REDACT),
        "stats": stats,
    }
