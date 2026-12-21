"""Sensors exposing oMLX serving statistics."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, UnitOfInformation, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import BINARY_UNIT_BASE, DOMAIN
from .coordinator import (
    OMLXDataUpdateCoordinator,
    human_bytes,
    human_count,
    is_finite_number,
    value_at,
)


@dataclass(frozen=True, kw_only=True)
class OMLXSensorEntityDescription(SensorEntityDescription):
    """Sensor description carrying the dotted path into the stats payload."""

    path: str


SENSORS: tuple[OMLXSensorEntityDescription, ...] = (
    OMLXSensorEntityDescription(
        key="total_tokens_served",
        name="Session total tokens served",
        icon="mdi:counter",
        native_unit_of_measurement="M tokens",
        suggested_display_precision=2,
        state_class=SensorStateClass.TOTAL_INCREASING,
        path="total_tokens_served",
    ),
    OMLXSensorEntityDescription(
        key="total_requests",
        name="Session total requests",
        icon="mdi:counter",
        state_class=SensorStateClass.TOTAL_INCREASING,
        path="total_requests",
    ),
    OMLXSensorEntityDescription(
        key="total_prompt_tokens",
        name="Session total prompt tokens",
        icon="mdi:text",
        native_unit_of_measurement="M tokens",
        suggested_display_precision=2,
        state_class=SensorStateClass.TOTAL_INCREASING,
        path="total_prompt_tokens",
    ),
    OMLXSensorEntityDescription(
        key="total_completion_tokens",
        name="Session total completion tokens",
        icon="mdi:text",
        native_unit_of_measurement="M tokens",
        suggested_display_precision=2,
        state_class=SensorStateClass.TOTAL_INCREASING,
        path="total_completion_tokens",
    ),
    OMLXSensorEntityDescription(
        key="total_cached_tokens",
        name="Session total cached tokens",
        icon="mdi:content-save",
        native_unit_of_measurement="M tokens",
        suggested_display_precision=2,
        state_class=SensorStateClass.TOTAL_INCREASING,
        path="total_cached_tokens",
    ),
    OMLXSensorEntityDescription(
        key="cache_efficiency",
        name="Session cache efficiency",
        native_unit_of_measurement=PERCENTAGE,
        icon="mdi:percent",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        path="cache_efficiency",
    ),
    OMLXSensorEntityDescription(
        key="avg_prefill_tps",
        name="Session average prefill speed",
        native_unit_of_measurement="tok/s",
        icon="mdi:speedometer",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        path="avg_prefill_tps",
    ),
    OMLXSensorEntityDescription(
        key="avg_generation_tps",
        name="Session average generation speed",
        native_unit_of_measurement="tok/s",
        icon="mdi:speedometer",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        path="avg_generation_tps",
    ),
    OMLXSensorEntityDescription(
        key="uptime_seconds",
        name="Uptime",
        icon="mdi:timer-outline",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_unit_of_measurement=UnitOfTime.MINUTES,
        suggested_display_precision=1,
        state_class=SensorStateClass.TOTAL_INCREASING,
        path="uptime_seconds",
    ),
    OMLXSensorEntityDescription(
        key="model_memory_used",
        name="Model memory used",
        icon="mdi:memory",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.BYTES,
        suggested_unit_of_measurement=UnitOfInformation.GIBIBYTES,
        suggested_display_precision=2,
        state_class=SensorStateClass.MEASUREMENT,
        path="active_models.model_memory_used",
    ),
    OMLXSensorEntityDescription(
        key="model_memory_max",
        name="Model memory limit",
        icon="mdi:memory",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.BYTES,
        suggested_unit_of_measurement=UnitOfInformation.GIBIBYTES,
        suggested_display_precision=2,
        state_class=SensorStateClass.MEASUREMENT,
        path="active_models.model_memory_max",
    ),
    OMLXSensorEntityDescription(
        key="total_active_requests",
        name="Active requests",
        icon="mdi:progress-clock",
        state_class=SensorStateClass.MEASUREMENT,
        path="active_models.total_active_requests",
    ),
    OMLXSensorEntityDescription(
        key="total_waiting_requests",
        name="Waiting requests",
        icon="mdi:clock-outline",
        state_class=SensorStateClass.MEASUREMENT,
        path="active_models.total_waiting_requests",
    ),
    OMLXSensorEntityDescription(
        key="loaded_models",
        name="Loaded models",
        icon="mdi:cube-outline",
        state_class=SensorStateClass.MEASUREMENT,
        path="loaded_models_count",
    ),
    OMLXSensorEntityDescription(
        key="memory_pressure_current",
        name="Memory pressure current",
        icon="mdi:memory",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.BYTES,
        suggested_unit_of_measurement=UnitOfInformation.GIBIBYTES,
        suggested_display_precision=2,
        state_class=SensorStateClass.MEASUREMENT,
        path="active_models.memory_pressure.current_bytes",
    ),
    OMLXSensorEntityDescription(
        key="memory_pressure_soft",
        name="Memory pressure soft limit",
        icon="mdi:gauge",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.BYTES,
        suggested_unit_of_measurement=UnitOfInformation.GIBIBYTES,
        suggested_display_precision=2,
        state_class=SensorStateClass.MEASUREMENT,
        path="active_models.memory_pressure.soft_bytes",
    ),
    OMLXSensorEntityDescription(
        key="memory_pressure_hard",
        name="Memory pressure hard limit",
        icon="mdi:alert",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.BYTES,
        suggested_unit_of_measurement=UnitOfInformation.GIBIBYTES,
        suggested_display_precision=2,
        state_class=SensorStateClass.MEASUREMENT,
        path="active_models.memory_pressure.hard_bytes",
    ),
    OMLXSensorEntityDescription(
        key="memory_pressure_level",
        name="Memory pressure level",
        icon="mdi:memory",
        path="active_models.memory_pressure.pressure_level",
    ),
    OMLXSensorEntityDescription(
        key="runtime_cache_files",
        name="SSD cache files",
        icon="mdi:file-multiple",
        state_class=SensorStateClass.MEASUREMENT,
        path="runtime_cache.total_num_files",
    ),
    OMLXSensorEntityDescription(
        key="runtime_cache_size",
        name="SSD cache size",
        icon="mdi:harddisk",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.BYTES,
        suggested_unit_of_measurement=UnitOfInformation.GIBIBYTES,
        suggested_display_precision=2,
        state_class=SensorStateClass.MEASUREMENT,
        path="runtime_cache.total_size_bytes",
    ),
    OMLXSensorEntityDescription(
        key="runtime_cache_disk_max",
        name="SSD cache limit",
        icon="mdi:harddisk",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.BYTES,
        suggested_unit_of_measurement=UnitOfInformation.GIBIBYTES,
        suggested_display_precision=2,
        state_class=SensorStateClass.MEASUREMENT,
        path="runtime_cache.disk_max_bytes",
    ),
    OMLXSensorEntityDescription(
        key="runtime_cache_hot_size",
        name="Hot cache size",
        icon="mdi:flash",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.BYTES,
        suggested_unit_of_measurement=UnitOfInformation.GIBIBYTES,
        suggested_display_precision=2,
        state_class=SensorStateClass.MEASUREMENT,
        path="runtime_cache.hot_cache_size_bytes",
    ),
    OMLXSensorEntityDescription(
        key="runtime_cache_hot_max",
        name="Hot cache limit",
        icon="mdi:flash",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.BYTES,
        suggested_unit_of_measurement=UnitOfInformation.GIBIBYTES,
        suggested_display_precision=2,
        state_class=SensorStateClass.MEASUREMENT,
        path="runtime_cache.hot_cache_max_bytes",
    ),
    OMLXSensorEntityDescription(
        key="runtime_cache_hot_entries",
        name="Hot cache entries",
        icon="mdi:cached",
        state_class=SensorStateClass.MEASUREMENT,
        path="runtime_cache.hot_cache_entries",
    ),
    OMLXSensorEntityDescription(
        key="device_chip",
        name="Chip",
        icon="mdi:cpu-64-bit",
        path="device_info.chip_name",
    ),
    OMLXSensorEntityDescription(
        key="device_gpu_cores",
        name="GPU cores",
        icon="mdi:video-3d",
        state_class=SensorStateClass.MEASUREMENT,
        path="device_info.gpu_cores",
    ),
    OMLXSensorEntityDescription(
        key="device_memory",
        name="Total memory",
        icon="mdi:memory",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.BYTES,
        suggested_unit_of_measurement=UnitOfInformation.GIBIBYTES,
        suggested_display_precision=2,
        state_class=SensorStateClass.MEASUREMENT,
        path="device_info.memory_gb",
    ),
    OMLXSensorEntityDescription(
        key="total_models",
        name="Discovered models",
        icon="mdi:apps",
        state_class=SensorStateClass.MEASUREMENT,
        path="models_total",
    ),
    OMLXSensorEntityDescription(
        key="usage_requests",
        name="Today requests",
        icon="mdi:counter",
        state_class=SensorStateClass.TOTAL_INCREASING,
        path="usage_today.requests",
    ),
    OMLXSensorEntityDescription(
        key="usage_prompt_tokens",
        name="Today prompt tokens",
        icon="mdi:text",
        native_unit_of_measurement="M tokens",
        suggested_display_precision=2,
        state_class=SensorStateClass.TOTAL_INCREASING,
        path="usage_today.prompt_tokens",
    ),
    OMLXSensorEntityDescription(
        key="usage_completion_tokens",
        name="Today completion tokens",
        icon="mdi:text",
        native_unit_of_measurement="M tokens",
        suggested_display_precision=2,
        state_class=SensorStateClass.TOTAL_INCREASING,
        path="usage_today.completion_tokens",
    ),
    OMLXSensorEntityDescription(
        key="usage_total_tokens",
        name="Today total tokens",
        icon="mdi:counter",
        native_unit_of_measurement="M tokens",
        suggested_display_precision=2,
        state_class=SensorStateClass.TOTAL_INCREASING,
        path="usage_today.total_tokens",
    ),
    OMLXSensorEntityDescription(
        key="usage_cached_tokens",
        name="Today cached tokens",
        icon="mdi:content-save",
        native_unit_of_measurement="M tokens",
        suggested_display_precision=2,
        state_class=SensorStateClass.TOTAL_INCREASING,
        path="usage_today.cached_tokens",
    ),
    OMLXSensorEntityDescription(
        key="usage_cache_efficiency",
        name="Today cache efficiency",
        native_unit_of_measurement=PERCENTAGE,
        icon="mdi:percent",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        path="usage_today.cache_efficiency",
    ),
    OMLXSensorEntityDescription(
        key="usage_generation_tps",
        name="Today generation speed",
        native_unit_of_measurement="tok/s",
        icon="mdi:speedometer",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        path="usage_today.generation_tps",
    ),
    OMLXSensorEntityDescription(
        key="usage_prefill_tps",
        name="Today prefill speed",
        native_unit_of_measurement="tok/s",
        icon="mdi:speedometer",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        path="usage_today.prefill_tps",
    ),
    OMLXSensorEntityDescription(
        key="usage_avg_request_seconds",
        name="Today average request time",
        native_unit_of_measurement=UnitOfTime.SECONDS,
        icon="mdi:timer-outline",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        path="usage_today.average_request_seconds",
    ),
    OMLXSensorEntityDescription(
        key="settings_max_concurrent_requests",
        name="Max concurrent requests",
        icon="mdi:layers",
        state_class=SensorStateClass.MEASUREMENT,
        path="settings.scheduler.max_concurrent_requests",
    ),
    OMLXSensorEntityDescription(
        key="settings_max_context_window",
        name="Max context window",
        icon="mdi:memory",
        state_class=SensorStateClass.MEASUREMENT,
        path="settings.sampling.max_context_window",
    ),
    OMLXSensorEntityDescription(
        key="settings_idle_timeout",
        name="Idle timeout",
        native_unit_of_measurement=UnitOfTime.SECONDS,
        icon="mdi:timer-outline",
        state_class=SensorStateClass.MEASUREMENT,
        path="settings.idle_timeout.idle_timeout_seconds",
    ),
    OMLXSensorEntityDescription(
        key="ssd_cache_free",
        name="SSD cache free",
        icon="mdi:harddisk",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.BYTES,
        suggested_unit_of_measurement=UnitOfInformation.GIBIBYTES,
        suggested_display_precision=2,
        state_class=SensorStateClass.MEASUREMENT,
        path="ssd_cache_free_bytes",
    ),
    OMLXSensorEntityDescription(
        key="total_prefilling_requests",
        name="Prefilling requests",
        icon="mdi:clock-outline",
        state_class=SensorStateClass.MEASUREMENT,
        path="total_prefilling_requests",
    ),
    OMLXSensorEntityDescription(
        key="total_generating_requests",
        name="Generating requests",
        icon="mdi:progress-clock",
        state_class=SensorStateClass.MEASUREMENT,
        path="total_generating_requests",
    ),
)

# Token counters are scaled to millions for display (unit "M tokens").
_TOKEN_KEYS = frozenset(
    {
        "total_tokens_served",
        "total_prompt_tokens",
        "total_completion_tokens",
        "total_cached_tokens",
        "usage_prompt_tokens",
        "usage_completion_tokens",
        "usage_total_tokens",
        "usage_cached_tokens",
    }
)

# Cumulative counterparts of the traffic/performance counters.
_ALLTIME_KEYS = frozenset(
    {
        "total_tokens_served",
        "total_requests",
        "total_prompt_tokens",
        "total_completion_tokens",
        "total_cached_tokens",
        "cache_efficiency",
        "avg_prefill_tps",
        "avg_generation_tps",
    }
)
ALLTIME_SENSORS: tuple[OMLXSensorEntityDescription, ...] = tuple(
    replace(
        description,
        key=f"alltime_{description.key}",
        name=f"All-time {description.name.removeprefix('Session ')}",
        path=f"alltime.{description.path}",
    )
    for description in SENSORS
    if description.key in _ALLTIME_KEYS
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Create oMLX stat sensors."""
    coordinator: OMLXDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        OMLXSensor(coordinator, entry, description)
        for description in (*SENSORS, *ALLTIME_SENSORS)
    )


class OMLXSensor(CoordinatorEntity, SensorEntity):
    """A single value from the oMLX stats payload."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: OMLXDataUpdateCoordinator,
        entry: ConfigEntry,
        description: OMLXSensorEntityDescription,
    ) -> None:
        """Initialize the sensor entity."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_device_info = coordinator.device_info
        self._last_signature = None

    @callback
    def _handle_coordinator_update(self) -> None:
        """Write state only when this sensor's value or availability changed.

        Keeps frequent polling cheap: with always_update=False the
        coordinator still notifies on any data change (e.g. uptime ticks
        every second), but unchanged sensors skip the state write.
        """
        signature = (
            self.native_value,
            self.extra_state_attributes,
            self.coordinator.last_update_success,
        )
        if signature == self._last_signature:
            return
        self._last_signature = signature
        super()._handle_coordinator_update()

    @property
    def _scale_divisor(self) -> int:
        """Token counters are scaled to millions (unit: M tokens)."""
        base_key = self.entity_description.key.removeprefix("alltime_")
        return 1_000_000 if base_key in _TOKEN_KEYS else 1

    @property
    def _scale_multiplier(self) -> int:
        """Device memory is reported in GiB; convert to bytes for data_size."""
        return (
            BINARY_UNIT_BASE**3
            if self.entity_description.key == "device_memory"
            else 1
        )

    @property
    def native_value(self) -> Any:
        """Return the value at this sensor's path."""
        value = value_at(self.coordinator.data or {}, self.entity_description.path)
        # bool is an int subclass but never a valid measurement here.
        if value is None or isinstance(value, (bool, dict, list)):
            return None
        if isinstance(value, (int, float)):
            # HA rejects non-finite numeric states; treat them as unknown.
            if not is_finite_number(value):
                return None
            divisor = self._scale_divisor
            if divisor != 1:
                scaled = round(value / divisor, 6)
                return scaled if is_finite_number(scaled) else None
            multiplier = self._scale_multiplier
            if multiplier != 1:
                scaled = value * multiplier
                return scaled if is_finite_number(scaled) else None
            return value
        if (
            self.entity_description.state_class is not None
            or self.entity_description.native_unit_of_measurement is not None
            or self.entity_description.device_class is not None
        ):
            return None
        return value

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Expose readable and raw forms next to the numeric state."""
        if self.entity_description.device_class == SensorDeviceClass.DATA_SIZE:
            readable = human_bytes(self.native_value)
            return {"human_readable": readable} if readable is not None else None
        if self._scale_divisor != 1:
            raw = value_at(self.coordinator.data or {}, self.entity_description.path)
            if not is_finite_number(raw):
                return None
            return {"human_readable": human_count(raw), "raw_value": raw}
        return None
