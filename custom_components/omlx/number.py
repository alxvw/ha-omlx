"""Number entity controlling how often oMLX stats are polled."""

from __future__ import annotations

from datetime import timedelta

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    CONF_UPDATE_INTERVAL,
    DEFAULT_UPDATE_INTERVAL,
    DOMAIN,
    MAX_UPDATE_INTERVAL,
    MIN_UPDATE_INTERVAL,
    STEP_UPDATE_INTERVAL,
)
from .coordinator import OMLXDataUpdateCoordinator, normalize_interval


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Create the update-interval number entity."""
    coordinator: OMLXDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([OMLXUpdateIntervalNumber(coordinator, entry)])


class OMLXUpdateIntervalNumber(CoordinatorEntity, NumberEntity):
    """Poll interval in seconds, adjustable from Home Assistant."""

    _attr_has_entity_name = True
    _attr_name = "Update interval"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = MIN_UPDATE_INTERVAL
    _attr_native_max_value = MAX_UPDATE_INTERVAL
    _attr_native_step = STEP_UPDATE_INTERVAL
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS
    _attr_icon = "mdi:timer-outline"

    def __init__(
        self, coordinator: OMLXDataUpdateCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_{CONF_UPDATE_INTERVAL}"
        self._attr_device_info = coordinator.device_info
        self._attr_native_value = normalize_interval(
            entry.options.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL)
        )
        self._last_signature = None

    @callback
    def _handle_coordinator_update(self) -> None:
        """Write state only when the interval or availability changed."""
        signature = (self.native_value, self.coordinator.last_update_success)
        if signature == self._last_signature:
            return
        self._last_signature = signature
        self.async_write_ha_state()

    async def async_set_native_value(self, value: float) -> None:
        """Apply a new interval and persist it in the config entry."""
        seconds = normalize_interval(value)
        self.hass.config_entries.async_update_entry(
            self._entry,
            options={**self._entry.options, CONF_UPDATE_INTERVAL: seconds},
        )
        self.coordinator.update_interval = timedelta(seconds=seconds)
        self._attr_native_value = seconds
        self.async_write_ha_state()
        await self.coordinator.async_request_refresh()
