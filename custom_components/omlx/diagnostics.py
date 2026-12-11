"""Diagnostics support for the oMLX integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import CONF_API_KEY, DOMAIN

TO_REDACT = {CONF_API_KEY, "owner_hash"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry.

    The whole payload is redacted for API-key fields, including anything
    nested in the stats data.
    """
    coordinator = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    stats = (coordinator.data or {}) if coordinator is not None else {}
    health = (
        {
            "last_update_success": coordinator.last_update_success,
            "consecutive_failures": coordinator._consecutive_failures,
            "poll_interval_seconds": (
                coordinator.update_interval.total_seconds()
                if coordinator.update_interval is not None
                else None
            ),
        }
        if coordinator is not None
        else {}
    )
    return async_redact_data(
        {"config_entry": dict(entry.data), "stats": stats, "coordinator": health},
        TO_REDACT,
    )
