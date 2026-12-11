"""Text entity for choosing the conversation chat model at runtime."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.text import TextEntity, TextEntityDescription, TextMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_CHAT_MODEL, DOMAIN
from .coordinator import OMLXDataUpdateCoordinator


@dataclass(frozen=True, kw_only=True)
class OMLXTextEntityDescription(TextEntityDescription):
    """Text description for the chat model entity."""


CHAT_MODEL = OMLXTextEntityDescription(
    key=CONF_CHAT_MODEL,
    name="Chat model",
    icon="mdi:chat-outline",
    mode=TextMode.TEXT,
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Create the chat model text entity."""
    coordinator: OMLXDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([OMLXChatModelText(coordinator, entry)])


class OMLXChatModelText(CoordinatorEntity, TextEntity):
    """Chat model id; blank means automatic (first loaded model)."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = TextMode.TEXT
    _attr_native_max_length = 255

    def __init__(
        self, coordinator: OMLXDataUpdateCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = CHAT_MODEL
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_{CONF_CHAT_MODEL}"
        self._attr_device_info = coordinator.device_info
        self._attr_native_value = coordinator.chat_model
        self._last_signature = None

    @callback
    def _handle_coordinator_update(self) -> None:
        """Write state only when the chat model or availability changed."""
        signature = (self.coordinator.chat_model, self.coordinator.last_update_success)
        if signature == self._last_signature:
            return
        self._last_signature = signature
        self._attr_native_value = self.coordinator.chat_model
        super()._handle_coordinator_update()

    async def async_set_value(self, value: str) -> None:
        """Apply a new chat model (blank = automatic) and persist it."""
        cleaned = value.strip()
        self.hass.config_entries.async_update_entry(
            self._entry,
            options={**self._entry.options, CONF_CHAT_MODEL: cleaned},
        )
        self.coordinator.chat_model = cleaned
        self._attr_native_value = cleaned
        self.async_write_ha_state()
