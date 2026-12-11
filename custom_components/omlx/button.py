"""Buttons for oMLX admin actions."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import OMLXDataUpdateCoordinator


@dataclass(frozen=True, kw_only=True)
class OMLXButtonEntityDescription(ButtonEntityDescription):
    """Button description carrying the admin action endpoint path."""

    path: str


BUTTONS: tuple[OMLXButtonEntityDescription, ...] = (
    OMLXButtonEntityDescription(
        key="reload_models",
        name="Reload models",
        icon="mdi:refresh",
        path="/admin/api/reload",
    ),
    OMLXButtonEntityDescription(
        key="restart_server",
        name="Restart server",
        icon="mdi:restart",
        path="/admin/api/server/restart",
    ),
    OMLXButtonEntityDescription(
        key="clear_session_stats",
        name="Clear session stats",
        icon="mdi:eraser",
        path="/admin/api/stats/clear",
    ),
    OMLXButtonEntityDescription(
        key="clear_alltime_stats",
        name="Clear all-time stats",
        icon="mdi:eraser",
        path="/admin/api/stats/clear-alltime",
    ),
    OMLXButtonEntityDescription(
        key="clear_ssd_cache",
        name="Clear SSD cache",
        icon="mdi:delete-sweep",
        path="/admin/api/ssd-cache/clear",
    ),
    OMLXButtonEntityDescription(
        key="clear_hot_cache",
        name="Clear hot cache",
        icon="mdi:delete-sweep",
        path="/admin/api/hot-cache/clear",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Create oMLX action buttons."""
    coordinator: OMLXDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        OMLXButton(coordinator, entry, description) for description in BUTTONS
    )


class OMLXButton(CoordinatorEntity, ButtonEntity):
    """A button that triggers an oMLX admin action, then refreshes data."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: OMLXDataUpdateCoordinator,
        entry: ConfigEntry,
        description: OMLXButtonEntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_device_info = coordinator.device_info

    async def async_press(self) -> None:
        """Run the action, then refresh so HA reflects the result."""
        await self.coordinator.async_post(self.entity_description.path)
        await self.coordinator.async_refresh()
