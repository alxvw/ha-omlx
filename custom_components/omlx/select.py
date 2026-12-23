"""Select entity for choosing the conversation chat model at runtime."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_CHAT_MODEL, DOMAIN
from .coordinator import OMLXDataUpdateCoordinator

AUTO_OPTION = "auto"

# No mode field: current HA renders selects as dropdowns unconditionally
# (SelectMode no longer exists in homeassistant.components.select).
CHAT_MODEL = SelectEntityDescription(
    key=CONF_CHAT_MODEL,
    name="Chat model",
    icon="mdi:chat-outline",
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Create the chat model select entity."""
    coordinator: OMLXDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([OMLXChatModelSelect(coordinator, entry)])


class OMLXChatModelSelect(CoordinatorEntity, SelectEntity):
    """Chat model selector; 'auto' means first loaded/discovered model."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self, coordinator: OMLXDataUpdateCoordinator, entry: ConfigEntry
    ) -> None:
        """Initialize the select entity."""
        super().__init__(coordinator)
        self.entity_description = CHAT_MODEL
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_{CONF_CHAT_MODEL}"
        self._attr_device_info = coordinator.device_info
        self._last_signature = None

    @property
    def options(self) -> list[str]:
        """Available model ids, with 'auto' first."""
        return self.coordinator.chat_model_options()

    @property
    def current_option(self) -> str | None:
        """Currently effective selection ('auto' when unset)."""
        return self.coordinator.chat_model or AUTO_OPTION

    @callback
    def _handle_coordinator_update(self) -> None:
        """Write state only when selection, options or availability changed."""
        signature = (
            self.coordinator.chat_model,
            tuple(self.coordinator.chat_model_options()),
            self.coordinator.last_update_success,
        )
        if signature == self._last_signature:
            return
        self._last_signature = signature
        super()._handle_coordinator_update()

    async def async_select_option(self, option: str) -> None:
        """Apply a new chat model (auto = automatic) and persist it."""
        cleaned = "" if option == AUTO_OPTION else option
        self.hass.config_entries.async_update_entry(
            self._entry,
            options={**self._entry.options, CONF_CHAT_MODEL: cleaned},
        )
        self.coordinator.chat_model = cleaned
        self._last_signature = (
            self.coordinator.chat_model,
            tuple(self.coordinator.chat_model_options()),
            self.coordinator.last_update_success,
        )
        self.async_write_ha_state()
