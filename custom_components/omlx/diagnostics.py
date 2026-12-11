"""Diagnostics support for the oMLX integration."""

from __future__ import annotations

import math
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import CONF_API_KEY, DOMAIN

TO_REDACT = {CONF_API_KEY, "owner_hash"}


def _sanitize(value: Any) -> Any:
    """Replace non-finite floats (invalid JSON) with None, recursively."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {key: _sanitize(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_sanitize(item) for item in value]
    return value


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry.

    The whole payload is redacted for API-key fields, including anything
    nested in the stats data.
    """
    coordinator = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    stats = _sanitize((coordinator.data or {}) if coordinator is not None else {})
    return async_redact_data(
        {"config_entry": dict(entry.data), "stats": stats}, TO_REDACT
    )
