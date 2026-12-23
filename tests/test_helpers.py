"""Unit tests for the integration's pure helpers.

Home Assistant and aiohttp are replaced with minimal stubs so the helpers
can be tested in a bare Python environment (as in CI) without installing
Home Assistant. Only stub the names coordinator.py touches at import time.
"""

from __future__ import annotations

import asyncio
import base64
import importlib.util
import json
import pathlib
import sys
import tempfile
import time
import types
import unittest
from dataclasses import dataclass
from datetime import timedelta
from enum import Enum
from typing import Generic, TypeVar


def _stub_module(name: str) -> types.ModuleType:
    module = types.ModuleType(name)
    sys.modules[name] = module
    return module


def _install_stubs() -> None:
    aiohttp = _stub_module("aiohttp")

    class ClientError(Exception):
        pass

    class ClientResponseError(ClientError):
        def __init__(
            self,
            request_info=None,
            history=(),
            *,
            status: int = 0,
            message: str = "",
            **kwargs: object,
        ) -> None:
            super().__init__(message or status)
            self.request_info = request_info
            self.history = history
            self.status = status
            self.message = message

    class ClientTimeout:
        def __init__(self, total: float | None = None) -> None:
            self.total = total

    class ClientConnectionError(ClientError):
        pass

    aiohttp.ClientError = ClientError
    aiohttp.ClientResponseError = ClientResponseError
    aiohttp.ClientTimeout = ClientTimeout
    aiohttp.ClientConnectionError = ClientConnectionError
    http_exceptions = _stub_module("aiohttp.http_exceptions")

    class LineTooLong(Exception):
        pass

    http_exceptions.LineTooLong = LineTooLong
    aiohttp.http_exceptions = http_exceptions

    config_entries = _stub_module("homeassistant.config_entries")

    class ConfigEntry:
        pass

    class AbortFlow(Exception):
        def __init__(self, reason: str) -> None:
            super().__init__(reason)
            self.reason = reason

    class ConfigFlow:
        def __init_subclass__(cls, **kwargs: object) -> None:
            pass

        def async_show_form(self, **kwargs: object) -> dict:
            return {"type": "form", **kwargs}

        def async_abort(self, **kwargs: object) -> dict:
            return {"type": "abort", **kwargs}

        def async_create_entry(self, **kwargs: object) -> dict:
            return {"type": "create_entry", **kwargs}

        def async_update_reload_and_abort(self, entry, **kwargs: object) -> dict:
            updates = getattr(self, "_updates", None)
            if updates is None:
                updates = []
                self._updates = updates
            updates.append((entry, kwargs))
            return {"type": "abort", "reason": kwargs.get("reason")}

        async def async_set_unique_id(self, unique_id: str) -> None:
            self._unique_id = unique_id

        def _abort_if_unique_id_configured(self) -> None:
            existing = self.hass.config_entries.async_entry_for_domain_unique_id(
                "omlx", self._unique_id
            )
            if existing is not None:
                raise AbortFlow("already_configured")

        def add_suggested_values_to_schema(self, schema, suggested):
            return {"schema": schema, "suggested": suggested}

    config_entries.ConfigEntry = ConfigEntry
    config_entries.ConfigFlow = ConfigFlow
    config_entries.ConfigFlowResult = dict
    config_entries.AbortFlow = AbortFlow

    core = _stub_module("homeassistant.core")
    core.HomeAssistant = object
    core.callback = lambda func: func

    const_module = _stub_module("homeassistant.const")

    class UnitOfInformation:
        BYTES = "B"
        GIBIBYTES = "GiB"

    class UnitOfTime:
        SECONDS = "s"
        MINUTES = "min"

    const_module.PERCENTAGE = "%"
    const_module.UnitOfInformation = UnitOfInformation
    const_module.UnitOfTime = UnitOfTime

    class EntityCategory:
        CONFIG = "config"

    class Platform:
        SENSOR = "sensor"
        NUMBER = "number"
        BUTTON = "button"
        CONVERSATION = "conversation"
        SELECT = "select"

    const_module.EntityCategory = EntityCategory
    const_module.Platform = Platform

    exceptions = _stub_module("homeassistant.exceptions")

    class ConfigEntryAuthFailed(Exception):
        pass

    class HomeAssistantError(Exception):
        pass

    exceptions.ConfigEntryAuthFailed = ConfigEntryAuthFailed
    exceptions.HomeAssistantError = HomeAssistantError

    _stub_module("homeassistant.components")
    diagnostics_pkg = _stub_module("homeassistant.components.diagnostics")

    def _async_redact_data(data, to_redact):
        if isinstance(data, list):
            return [_async_redact_data(item, to_redact) for item in data]
        if isinstance(data, dict):
            return {
                key: (
                    "**REDACTED**"
                    if key in to_redact
                    else _async_redact_data(value, to_redact)
                )
                for key, value in data.items()
            }
        return data

    diagnostics_pkg.async_redact_data = _async_redact_data

    probatio = _stub_module("probatio")

    def _to_openapi(schema, custom_serializer=None, openapi_version=None):
        return {
            "type": "object",
            "properties": {"entity_id": {"type": "string"}},
            "oneOf": [{}],
        }

    probatio.to_openapi = _to_openapi

    llm_module = _stub_module("homeassistant.helpers.llm")
    llm_module.LLM_API_ASSIST = "assist"
    llm_module.LLM_API_HOME_ASSISTANT = "homeassistant"

    @dataclass
    class ToolInput:
        tool_name: str
        tool_args: dict
        id: str = "generated-id"
        external: bool = False

    @dataclass
    class ToolResult:
        data: dict
        error: bool = False

    llm_module.ToolInput = ToolInput
    llm_module.ToolResult = ToolResult

    conversation_module = _stub_module("homeassistant.components.conversation")

    @dataclass(frozen=True)
    class SystemContent:
        content: str

    @dataclass(frozen=True)
    class UserContent:
        content: str
        attachments: list | None = None

    @dataclass(frozen=True)
    class AssistantContent:
        agent_id: str
        content: str | None = None
        thinking_content: str | None = None
        tool_calls: list | None = None

    @dataclass(frozen=True)
    class ToolResultContent:
        agent_id: str
        tool_call_id: str
        tool_name: str
        result: object = None
        tool_result: object = None

    class ChatLog:
        pass

    class ConversationEntity:
        async def async_added_to_hass(self) -> None:
            pass

        async def async_will_remove_from_hass(self) -> None:
            pass

    class ConversationEntityFeature:
        CONTROL = 1

    class ConverseError(Exception):
        def as_conversation_result(self):
            return {"type": "error_result", "speech": str(self)}

    def _async_get_result_from_chat_log(user_input, chat_log):
        last = chat_log.content[-1] if chat_log.content else None
        return {"type": "result", "speech": getattr(last, "content", None)}

    conversation_module.AssistantContent = AssistantContent
    conversation_module.ChatLog = ChatLog
    conversation_module.ConversationEntity = ConversationEntity
    conversation_module.ConversationEntityFeature = ConversationEntityFeature
    conversation_module.ConverseError = ConverseError
    conversation_module.SystemContent = SystemContent
    conversation_module.ToolResultContent = ToolResultContent
    conversation_module.UserContent = UserContent
    conversation_module.async_get_result_from_chat_log = (
        _async_get_result_from_chat_log
    )
    conversation_module.async_set_agent = lambda *args: None
    conversation_module.async_unset_agent = lambda *args: None

    sensor_pkg = _stub_module("homeassistant.components.sensor")

    class SensorDeviceClass(str, Enum):
        DURATION = "duration"
        DATA_SIZE = "data_size"

    class SensorStateClass(str, Enum):
        TOTAL_INCREASING = "total_increasing"
        MEASUREMENT = "measurement"

    @dataclass(frozen=True, kw_only=True)
    class SensorEntityDescription:
        key: str = ""
        name: str | None = None
        icon: str | None = None
        device_class: object = None
        native_unit_of_measurement: object = None
        suggested_unit_of_measurement: object = None
        suggested_display_precision: int | None = None
        state_class: object = None
        entity_registry_enabled_default: bool = True
        entity_category: object = None

    class SensorEntity:
        pass

    sensor_pkg.SensorDeviceClass = SensorDeviceClass
    sensor_pkg.SensorStateClass = SensorStateClass
    sensor_pkg.SensorEntityDescription = SensorEntityDescription
    sensor_pkg.SensorEntity = SensorEntity

    button_pkg = _stub_module("homeassistant.components.button")

    @dataclass(frozen=True, kw_only=True)
    class ButtonEntityDescription:
        key: str = ""
        name: str | None = None
        icon: str | None = None

    class ButtonEntity:
        pass

    button_pkg.ButtonEntity = ButtonEntity
    button_pkg.ButtonEntityDescription = ButtonEntityDescription

    number_pkg = _stub_module("homeassistant.components.number")

    class NumberMode:
        BOX = "box"

    class NumberEntity:
        @property
        def native_value(self):
            return self._attr_native_value

    @dataclass(frozen=True, kw_only=True)
    class NumberEntityDescription:
        key: str = ""
        name: str | None = None
        icon: str | None = None
        setter: str = ""
        default: int = 0

    number_pkg.NumberEntity = NumberEntity
    number_pkg.NumberMode = NumberMode
    number_pkg.NumberEntityDescription = NumberEntityDescription

    select_pkg = _stub_module("homeassistant.components.select")

    @dataclass(frozen=True, kw_only=True)
    class SelectEntityDescription:
        key: str = ""
        name: str | None = None
        icon: str | None = None

    class SelectEntity:
        pass

    select_pkg.SelectEntity = SelectEntity
    select_pkg.SelectEntityDescription = SelectEntityDescription

    entity_platform = _stub_module("homeassistant.helpers.entity_platform")
    entity_platform.AddEntitiesCallback = object

    _stub_module("homeassistant.helpers")
    aiohttp_client = _stub_module("homeassistant.helpers.aiohttp_client")
    aiohttp_client.async_get_clientsession = lambda hass: None

    device_registry = _stub_module("homeassistant.helpers.device_registry")

    class DeviceInfo(dict):
        def __init__(self, **kwargs: object) -> None:
            super().__init__(**kwargs)

    device_registry.DeviceInfo = DeviceInfo

    update_coordinator = _stub_module("homeassistant.helpers.update_coordinator")
    data_t = TypeVar("data_t")

    class DataUpdateCoordinator(Generic[data_t]):
        def __init__(self, *args: object, **kwargs: object) -> None:
            self.config_entry = kwargs.get("config_entry")

    class UpdateFailed(Exception):
        pass

    class CoordinatorEntity:
        def __init__(self, coordinator) -> None:
            self.coordinator = coordinator

        def _handle_coordinator_update(self) -> None:
            self.async_write_ha_state()

    update_coordinator.DataUpdateCoordinator = DataUpdateCoordinator
    update_coordinator.UpdateFailed = UpdateFailed
    update_coordinator.CoordinatorEntity = CoordinatorEntity

    voluptuous = _stub_module("voluptuous")
    voluptuous.Schema = lambda schema=None, *args, **kwargs: schema
    voluptuous.Required = lambda key, default=None: key
    voluptuous.Optional = lambda key, default=None: key
    voluptuous.All = lambda *args, **kwargs: args
    voluptuous.Coerce = lambda converter: converter
    voluptuous.Range = lambda **kwargs: (lambda value: value)
    voluptuous.Length = lambda **kwargs: (lambda value: value)

    selector = _stub_module("homeassistant.helpers.selector")

    class TextSelector:
        def __init__(self, config=None) -> None:
            self.config = config

    class TextSelectorConfig:
        def __init__(self, type=None) -> None:
            self.type = type

    class TextSelectorType:
        PASSWORD = "password"

    class BooleanSelector:
        pass

    selector.TextSelector = TextSelector
    selector.TextSelectorConfig = TextSelectorConfig
    selector.TextSelectorType = TextSelectorType
    selector.BooleanSelector = BooleanSelector

    # Load custom_components.omlx.coordinator without executing the
    # integration package __init__ (which needs a full HA runtime).
    root = pathlib.Path(__file__).resolve().parent.parent
    pkg = _stub_module("custom_components")
    pkg.__path__ = [str(root / "custom_components")]  # type: ignore[attr-defined]
    sub = _stub_module("custom_components.omlx")
    sub.__path__ = [str(root / "custom_components" / "omlx")]  # type: ignore[attr-defined]


_install_stubs()

from custom_components.omlx import coordinator as coord_module
from custom_components.omlx.coordinator import (
    base_url,
    human_bytes,
    human_count,
    normalize_interval,
    parse_host_port,
)


class ParseHostPortTests(unittest.TestCase):
    def test_cases(self) -> None:
        cases = {
            "192.168.1.70": ("192.168.1.70", None),
            "192.168.1.70:9000": ("192.168.1.70", 9000),
            "myhost.local:8443": ("myhost.local", 8443),
            "::1": ("::1", None),
            "[::1]": ("::1", None),
            "[::1]:9000": ("::1", 9000),
            "http://user@host:8443/api": ("host", 8443),
            "https://host": ("host", None),
            "http://[::1]:9000/x": ("::1", 9000),
            "http://[::1": ("", None),
            "http://h:99999": ("h", None),
            "https://host:0": ("host", None),
            "host:99999": ("host", None),
            "host:abc": ("host", None),
            "host:²": ("host", None),
            "host:": ("host", None),
            ":8000": ("", 8000),
            "host:0": ("host", None),
            "[::1]:99999": ("::1", None),
            "host:" + "9" * 100: ("host", None),
            "host/": ("host", None),
            "host:8000/path": ("host", 8000),
            "": ("", None),
            "  spaced.local  ": ("spaced.local", None),
            "MyHost.LOCAL:8443": ("myhost.local", 8443),
            "HTTPS://User@HOST:8443/x": ("host", 8443),
            "[::A]:9000": ("::a", 9000),
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(parse_host_port(value), expected)


class NormalizeIntervalTests(unittest.TestCase):
    def test_bounds_and_fallbacks(self) -> None:
        cases = [
            (15, 15),
            (1, 1),
            (0, 1),
            (99999, 3600),
            ("120", 120),
            (None, 15),
            (True, 15),
            (False, 15),
            ("abc", 15),
            (float("nan"), 15),
            (float("inf"), 15),
            (7.9, 7),
        ]
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(normalize_interval(value), expected)
        self.assertEqual(normalize_interval("abc", 5), 5)
        self.assertEqual(normalize_interval(None, 5), 5)


class HumanBytesTests(unittest.TestCase):
    def test_binary_labels(self) -> None:
        cases = {
            0: "0 B",
            512: "512 B",
            1023: "1023 B",
            1024: "1.00 KiB",
            219431944: "209.27 MiB",
            12929909768: "12.04 GiB",
            125507412992: "116.89 GiB",
            1024**4: "1.00 TiB",
            1024**5: "1.00 PiB",
            -2048: "-2.00 KiB",
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(human_bytes(value), expected)

    def test_passthrough(self) -> None:
        self.assertIsNone(human_bytes(None))
        self.assertEqual(human_bytes("ok"), "ok")
        self.assertEqual(human_bytes(True), True)
        self.assertIsNone(human_bytes(float("inf")))
        self.assertIsNone(human_bytes(float("nan")))
        self.assertIsNone(human_bytes(10**400))


class HumanCountTests(unittest.TestCase):
    def test_tiers(self) -> None:
        cases = {
            0: "0",
            999: "999",
            1649: "1.65 K",
            45008437: "45.01 M",
            1234567890: "1.23 G",
            -2048: "-2.05 K",
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(human_count(value), expected)
        self.assertIsNone(human_count(None))
        self.assertIsNone(human_count(float("inf")))
        self.assertIsNone(human_count(float("-inf")))
        self.assertIsNone(human_count(float("nan")))
        self.assertIsNone(human_count(10**400))


class BaseUrlTests(unittest.TestCase):
    def test_schemes_and_ipv6(self) -> None:
        self.assertEqual(base_url("192.168.1.70", 8000), "http://192.168.1.70:8000")
        self.assertEqual(
            base_url("192.168.1.70", 8443, True), "https://192.168.1.70:8443"
        )
        self.assertEqual(base_url("::1", 8000), "http://[::1]:8000")
        self.assertEqual(base_url("[::1]", 8000, True), "https://[::1]:8000")


class CoordinatorUpdateTests(unittest.IsolatedAsyncioTestCase):
    """Behavioral tests for OMLXDataUpdateCoordinator._async_update_data."""

    def setUp(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.session_models: list = []
        self.session_active_models = True
        self.runtime_cache: dict = {
            "disk_max_bytes": 1000,
            "total_size_bytes": 400,
        }
        self.stats_modes = {"session": "ok", "alltime": "ok"}
        self.usage_totals: object = {"requests": 3, "total_tokens": 45008437}
        self.models_value: object = [{"id": "m1"}, {"id": "m2"}, {"id": "m3"}, "junk"]
        self.device_value: object = {
            "chip_name": "M6",
            "gpu_cores": 12,
            "memory_gb": 16,
            "owner_hash": "abc123",
        }
        self.settings_value: object = {"scheduler": {"max_concurrent_requests": 4}}
        self.json_modes = {
            "device": "ok",
            "models": "ok",
            "usage": "ok",
            "settings": "ok",
        }
        self._orig_stats = coord_module.async_fetch_stats
        self._orig_json = coord_module.async_fetch_json
        coord_module.async_fetch_stats = self._fake_stats
        coord_module.async_fetch_json = self._fake_json
        self.addCleanup(self._restore)

    def _restore(self) -> None:
        coord_module.async_fetch_stats = self._orig_stats
        coord_module.async_fetch_json = self._orig_json

    def _maybe_raise(self, mode: str) -> None:
        aiohttp = sys.modules["aiohttp"]
        if mode == "401":
            raise aiohttp.ClientResponseError(status=401)
        if mode == "403":
            raise aiohttp.ClientResponseError(status=403)
        if mode == "conn":
            raise aiohttp.ClientConnectionError("down")
        if mode == "cancel":
            raise asyncio.CancelledError

    async def _fake_stats(self, hass, connection, scope="session"):
        self.calls.append(("stats", scope))
        self._maybe_raise(self.stats_modes[scope])
        payload: dict = {"scope": scope}
        if self.session_active_models:
            payload["active_models"] = {"models": self.session_models}
        if scope == "session":
            payload["runtime_cache"] = self.runtime_cache
        return payload

    async def _fake_json(self, hass, connection, path):
        self.calls.append(("json", path))
        if path == "/admin/api/device-info":
            self._maybe_raise(self.json_modes["device"])
            return self.device_value
        if path == "/admin/api/usage?range=today":
            self._maybe_raise(self.json_modes["usage"])
            return {"totals": self.usage_totals}
        if path == "/admin/api/global-settings":
            self._maybe_raise(self.json_modes["settings"])
            return self.settings_value
        self._maybe_raise(self.json_modes["models"])
        return {"models": self.models_value}

    def _make_coordinator(self):
        coord = coord_module.OMLXDataUpdateCoordinator.__new__(
            coord_module.OMLXDataUpdateCoordinator
        )
        coord.hass = object()
        coord.host = "h"
        coord.port = 8000
        coord.api_key = "k"
        coord.use_https = False
        coord.verify_ssl = True
        coord._connection = coord_module._Connection("h", 8000, "k", False, True, "")
        coord._alltime_data = None
        coord._alltime_fetched_at = float("-inf")
        coord._device_info_data = None
        coord._device_info_fetched_at = float("-inf")
        coord._models_total = None
        coord._models_fetched_at = float("-inf")
        coord._usage_today_data = None
        coord._usage_fetched_at = float("-inf")
        coord._settings_data = None
        coord._settings_fetched_at = float("-inf")
        coord._idle_interval = 15
        coord._loaded_interval = 5
        coord._models_loaded = False
        coord._consecutive_failures = 0
        coord._failure_since = None
        coord._post_grace_failures = 0
        coord._update_lock = asyncio.Lock()
        coord.update_interval = timedelta(seconds=15)
        return coord

    def test_chat_model_options_precedence(self) -> None:
        entry = types.SimpleNamespace(
            entry_id="e1",
            title="t",
            data={
                "host": "h",
                "port": 8000,
                "api_key": "k",
                "chat_model": "data-model",
            },
            options={"chat_model": "opt-model"},
        )
        coord = coord_module.OMLXDataUpdateCoordinator(object(), entry)
        self.assertEqual(coord.chat_model, "opt-model")
        entry.options = {}
        coord = coord_module.OMLXDataUpdateCoordinator(object(), entry)
        self.assertEqual(coord.chat_model, "data-model")
        self.assertIs(coord.config_entry, entry)

    def test_legacy_entry_normalizes_host_port_and_scheme(self) -> None:
        entry = types.SimpleNamespace(
            entry_id="e1",
            title="t",
            data={
                "host": "HTTPS://Proxy.Local:8443",
                "port": 8000,
                "api_key": "k",
                "use_https": False,
            },
            options={},
        )
        coord = coord_module.OMLXDataUpdateCoordinator(object(), entry)
        self.assertEqual(coord.host, "proxy.local")
        self.assertEqual(coord.port, 8443)
        self.assertTrue(coord.use_https)

    def test_initial_fetch_timestamps_are_due(self) -> None:
        # Regression: 0.0 sentinels look "recent" on a freshly booted host
        # whose monotonic clock is still below the refresh interval.
        entry = types.SimpleNamespace(
            entry_id="e1",
            title="t",
            data={"host": "h", "port": 8000, "api_key": "k"},
            options={},
        )
        coord = coord_module.OMLXDataUpdateCoordinator(object(), entry)
        self.assertEqual(coord._alltime_fetched_at, float("-inf"))
        self.assertEqual(coord._device_info_fetched_at, float("-inf"))
        self.assertEqual(coord._models_fetched_at, float("-inf"))

    async def test_first_poll_merges_all_endpoints(self) -> None:
        coord = self._make_coordinator()
        data = await coord._async_update_data()
        self.assertEqual(
            data["alltime"], {"scope": "alltime", "active_models": {"models": []}}
        )
        self.assertEqual(
            data["device_info"],
            {"chip_name": "M6", "gpu_cores": 12, "memory_gb": 16},
        )
        self.assertEqual(data["models_total"], 3)
        self.assertEqual(data["usage_today"]["requests"], 3)
        self.assertEqual(
            data["settings"]["scheduler"]["max_concurrent_requests"], 4
        )
        self.assertEqual(
            sorted(self.calls),
            sorted(
                [
                    ("stats", "session"),
                    ("stats", "alltime"),
                    ("json", "/admin/api/device-info"),
                    ("json", "/admin/api/models"),
                    ("json", "/admin/api/usage?range=today"),
                    ("json", "/admin/api/global-settings"),
                ]
            ),
        )

    async def test_second_poll_session_only(self) -> None:
        coord = self._make_coordinator()
        await coord._async_update_data()
        self.calls.clear()
        await coord._async_update_data()
        self.assertEqual(self.calls, [("stats", "session")])

    async def test_usage_settings_failure_keeps_previous(self) -> None:
        coord = self._make_coordinator()
        data = await coord._async_update_data()
        self.assertEqual(data["usage_today"]["requests"], 3)
        self.json_modes["usage"] = "conn"
        self.json_modes["settings"] = "conn"
        coord._usage_fetched_at = time.monotonic() - 301
        coord._settings_fetched_at = time.monotonic() - 301
        data = await coord._async_update_data()
        self.assertEqual(data["usage_today"]["requests"], 3)
        self.assertEqual(
            data["settings"]["scheduler"]["max_concurrent_requests"], 4
        )

    async def test_malformed_settings_keeps_previous(self) -> None:
        coord = self._make_coordinator()
        data = await coord._async_update_data()
        self.assertEqual(
            data["settings"]["scheduler"]["max_concurrent_requests"], 4
        )
        self.settings_value = {"unexpected": {"section": 1}}
        coord._settings_fetched_at = time.monotonic() - 301
        data = await coord._async_update_data()
        self.assertEqual(
            data["settings"]["scheduler"]["max_concurrent_requests"], 4
        )

    async def test_session_failure_grace_then_backoff(self) -> None:
        coord = self._make_coordinator()
        self.stats_modes["session"] = "conn"
        with self.assertRaises(coord_module.UpdateFailed):
            await coord._async_update_data()
        # Within the grace window the interval stays at the configured value.
        self.assertEqual(coord.update_interval, timedelta(seconds=15))
        # Simulate the outage having lasted past the grace period.
        coord._failure_since = time.monotonic() - 301
        with self.assertRaises(coord_module.UpdateFailed):
            await coord._async_update_data()
        self.assertEqual(coord.update_interval, timedelta(seconds=30))

    async def test_models_refresh_hourly(self) -> None:
        coord = self._make_coordinator()
        await coord._async_update_data()
        self.calls.clear()
        # 301 s later: all-time is due, the hourly models count is not.
        coord._models_fetched_at = time.monotonic() - 301
        coord._alltime_fetched_at = time.monotonic() - 301
        await coord._async_update_data()
        self.assertNotIn(("json", "/admin/api/models"), self.calls)
        self.assertIn(("stats", "alltime"), self.calls)
        # 3601 s later: models due again.
        self.calls.clear()
        coord._models_fetched_at = time.monotonic() - 3601
        coord._alltime_fetched_at = time.monotonic() - 3601
        await coord._async_update_data()
        self.assertIn(("json", "/admin/api/models"), self.calls)

    async def test_loaded_interval_switching(self) -> None:
        coord = self._make_coordinator()
        self.session_models = []
        await coord._async_update_data()
        self.assertFalse(coord._models_loaded)
        self.assertEqual(coord.update_interval, timedelta(seconds=15))
        self.session_models = [{"id": "m"}]
        await coord._async_update_data()
        self.assertTrue(coord._models_loaded)
        self.assertEqual(coord.update_interval, timedelta(seconds=5))
        self.session_models = ["junk"]
        await coord._async_update_data()
        self.assertFalse(coord._models_loaded)
        self.assertEqual(coord.update_interval, timedelta(seconds=15))
        self.session_models = []
        await coord._async_update_data()
        self.assertEqual(coord.update_interval, timedelta(seconds=15))

    async def test_missing_active_models_marks_not_loaded(self) -> None:
        coord = self._make_coordinator()
        coord._models_loaded = True
        self.session_active_models = False
        data = await coord._async_update_data()
        self.assertFalse(coord._models_loaded)
        self.assertNotIn("loaded_models_count", data)
        self.assertEqual(coord.update_interval, timedelta(seconds=15))

    async def test_ssd_free_derived(self) -> None:
        coord = self._make_coordinator()
        self.runtime_cache = {"disk_max_bytes": 100, "total_size_bytes": 250}
        data = await coord._async_update_data()
        self.assertEqual(data["ssd_cache_free_bytes"], 0)
        self.runtime_cache = {}
        data = await coord._async_update_data()
        self.assertNotIn("ssd_cache_free_bytes", data)
        self.runtime_cache = {"disk_max_bytes": float("inf"), "total_size_bytes": 1}
        data = await coord._async_update_data()
        self.assertNotIn("ssd_cache_free_bytes", data)
        self.runtime_cache = {"disk_max_bytes": 100, "total_size_bytes": float("nan")}
        data = await coord._async_update_data()
        self.assertNotIn("ssd_cache_free_bytes", data)
        self.runtime_cache = {"disk_max_bytes": True, "total_size_bytes": 1}
        data = await coord._async_update_data()
        self.assertNotIn("ssd_cache_free_bytes", data)
        self.runtime_cache = {"disk_max_bytes": 10**400, "total_size_bytes": 1}
        data = await coord._async_update_data()
        self.assertNotIn("ssd_cache_free_bytes", data)
        self.runtime_cache = {"disk_max_bytes": 100, "total_size_bytes": 10**400}
        data = await coord._async_update_data()
        self.assertNotIn("ssd_cache_free_bytes", data)

    async def test_concurrent_updates_are_serialized(self) -> None:
        coord = self._make_coordinator()
        active = 0
        max_active = 0
        orig_stats = coord_module.async_fetch_stats

        async def slow_stats(hass, connection, scope="session"):
            nonlocal active, max_active
            if scope == "session":
                active += 1
                max_active = max(max_active, active)
                await asyncio.sleep(0)
                active -= 1
            return {"active_models": {"models": []}}

        coord_module.async_fetch_stats = slow_stats
        self.addCleanup(
            setattr, coord_module, "async_fetch_stats", orig_stats
        )
        await asyncio.gather(
            coord._async_update_data(), coord._async_update_data()
        )
        self.assertEqual(max_active, 1)

    async def test_malformed_loaded_models_not_counted(self) -> None:
        coord = self._make_coordinator()
        self.session_models = [{}, {"id": ""}, {"id": "m1"}, "junk"]
        data = await coord._async_update_data()
        self.assertEqual(data["loaded_models_count"], 1)
        self.assertTrue(coord._models_loaded)

    async def test_settings_payload_is_whitelisted(self) -> None:
        coord = self._make_coordinator()
        self.json_modes["settings"] = "ok"
        coord._store_settings(
            {
                "scheduler": {"max_concurrent_requests": 4, "extra": 1},
                "sampling": {"max_context_window": 8192, "other": 2},
                "idle_timeout": {"idle_timeout_seconds": 300, "x": 3},
                "secret": "must-not-be-stored",
            },
            time.monotonic(),
        )
        self.assertEqual(
            coord._settings_data,
            {
                "scheduler": {"max_concurrent_requests": 4},
                "sampling": {"max_context_window": 8192},
                "idle_timeout": {"idle_timeout_seconds": 300},
            },
        )

    async def test_device_auth_failure_raises(self) -> None:
        auth_failed = sys.modules["homeassistant.exceptions"].ConfigEntryAuthFailed
        coord = self._make_coordinator()
        self.json_modes["device"] = "401"
        with self.assertRaises(auth_failed):
            await coord._async_update_data()

    async def test_phase_counts_derived(self) -> None:
        coord = self._make_coordinator()
        self.session_models = [
            {"id": "m1", "prefilling": [{}, {}], "generating": [{}]},
            {"id": "m2", "prefilling": [], "generating": [{}, {}, {}]},
            "junk",
            {"id": "m3"},
        ]
        data = await coord._async_update_data()
        self.assertEqual(data["total_prefilling_requests"], 2)
        self.assertEqual(data["total_generating_requests"], 4)
        self.assertEqual(data["loaded_models_count"], 3)

    async def test_alltime_stale_fallback(self) -> None:
        coord = self._make_coordinator()
        await coord._async_update_data()
        self.stats_modes["alltime"] = "conn"
        coord._alltime_fetched_at = time.monotonic() - 301
        data = await coord._async_update_data()
        self.assertEqual(
            data["alltime"], {"scope": "alltime", "active_models": {"models": []}}
        )

    async def test_alltime_auth_failure_raises(self) -> None:
        auth_failed = sys.modules["homeassistant.exceptions"].ConfigEntryAuthFailed
        coord = self._make_coordinator()
        self.stats_modes["alltime"] = "401"
        with self.assertRaises(auth_failed):
            await coord._async_update_data()

    async def test_alltime_auth_failure_raises_403(self) -> None:
        auth_failed = sys.modules["homeassistant.exceptions"].ConfigEntryAuthFailed
        coord = self._make_coordinator()
        self.stats_modes["alltime"] = "403"
        with self.assertRaises(auth_failed):
            await coord._async_update_data()

    async def test_alltime_first_fetch_failure_fails_update(self) -> None:
        coord = self._make_coordinator()
        self.stats_modes["alltime"] = "conn"
        with self.assertRaises(coord_module.UpdateFailed):
            await coord._async_update_data()
        self.assertEqual(coord._consecutive_failures, 1)

    async def test_auth_failure_mapping(self) -> None:
        auth_failed = sys.modules["homeassistant.exceptions"].ConfigEntryAuthFailed
        coord = self._make_coordinator()
        self.stats_modes["session"] = "401"
        with self.assertRaises(auth_failed):
            await coord._async_update_data()
        self.assertEqual(coord._consecutive_failures, 0)

    async def test_auth_failure_mapping_403(self) -> None:
        auth_failed = sys.modules["homeassistant.exceptions"].ConfigEntryAuthFailed
        coord = self._make_coordinator()
        self.stats_modes["session"] = "403"
        with self.assertRaises(auth_failed):
            await coord._async_update_data()
        self.assertEqual(coord._consecutive_failures, 0)

    async def test_device_failure_swallowed(self) -> None:
        coord = self._make_coordinator()
        self.json_modes["device"] = "conn"
        self.json_modes["models"] = "conn"
        data = await coord._async_update_data()
        self.assertIsNone(data["device_info"])
        self.assertIsNone(data["models_total"])

    async def test_backoff_doubles_and_caps(self) -> None:
        coord = self._make_coordinator()
        self.stats_modes["session"] = "conn"
        with self.assertRaises(coord_module.UpdateFailed):
            await coord._async_update_data()
        # Past the grace window each failure doubles the probe interval,
        # capped at UNREACHABLE_MAX_PROBE_INTERVAL (1800 s with idle=15).
        coord._failure_since = time.monotonic() - 301
        for expected in (30, 60, 120, 240, 480, 960, 1800, 1800):
            with self.assertRaises(coord_module.UpdateFailed):
                await coord._async_update_data()
            self.assertEqual(coord.update_interval, timedelta(seconds=expected))

    async def test_backoff_never_speeds_up_configured_interval(self) -> None:
        coord = self._make_coordinator()
        coord._idle_interval = 60
        coord.update_interval = timedelta(seconds=60)
        self.stats_modes["session"] = "conn"
        with self.assertRaises(coord_module.UpdateFailed):
            await coord._async_update_data()
        self.assertEqual(coord.update_interval, timedelta(seconds=60))
        coord._failure_since = time.monotonic() - 301
        for expected in (120, 240, 480, 960, 1800, 1800):
            with self.assertRaises(coord_module.UpdateFailed):
                await coord._async_update_data()
            self.assertEqual(coord.update_interval, timedelta(seconds=expected))

    async def test_success_resets_backoff(self) -> None:
        coord = self._make_coordinator()
        self.stats_modes["session"] = "conn"
        with self.assertRaises(coord_module.UpdateFailed):
            await coord._async_update_data()
        coord._failure_since = time.monotonic() - 301
        with self.assertRaises(coord_module.UpdateFailed):
            await coord._async_update_data()
        self.assertEqual(coord.update_interval, timedelta(seconds=30))
        self.stats_modes["session"] = "ok"
        await coord._async_update_data()
        self.assertEqual(coord._consecutive_failures, 0)
        self.assertIsNone(coord._failure_since)
        self.assertEqual(coord._post_grace_failures, 0)
        self.assertEqual(coord.update_interval, timedelta(seconds=15))

    def test_set_interval_resets_backoff(self) -> None:
        coord = self._make_coordinator()
        coord._consecutive_failures = 3
        coord._failure_since = time.monotonic()
        coord._post_grace_failures = 2
        coord.set_update_interval(20)
        self.assertEqual(coord._consecutive_failures, 0)
        self.assertIsNone(coord._failure_since)
        self.assertEqual(coord._post_grace_failures, 0)
        self.assertEqual(coord.update_interval, timedelta(seconds=20))
        coord._models_loaded = True
        coord._consecutive_failures = 2
        coord._failure_since = time.monotonic()
        coord._post_grace_failures = 1
        coord.set_loaded_update_interval(7)
        self.assertEqual(coord._loaded_interval, 7)
        self.assertEqual(coord._consecutive_failures, 0)
        self.assertIsNone(coord._failure_since)
        self.assertEqual(coord._post_grace_failures, 0)
        self.assertEqual(coord.update_interval, timedelta(seconds=7))

    async def test_cancellation_propagates(self) -> None:
        # Session cancellation is not converted to UpdateFailed/backoff.
        coord = self._make_coordinator()
        self.stats_modes["session"] = "cancel"
        with self.assertRaises(asyncio.CancelledError):
            await coord._async_update_data()
        self.assertEqual(coord._consecutive_failures, 0)

        # All-time cancellation propagates even with stale data available.
        self.stats_modes["session"] = "ok"
        coord = self._make_coordinator()
        await coord._async_update_data()
        self.stats_modes["alltime"] = "cancel"
        coord._alltime_fetched_at = time.monotonic() - 301
        with self.assertRaises(asyncio.CancelledError):
            await coord._async_update_data()

        # Swallowed endpoints propagate cancellation too.
        self.stats_modes["alltime"] = "ok"
        coord = self._make_coordinator()
        self.json_modes["device"] = "cancel"
        with self.assertRaises(asyncio.CancelledError):
            await coord._async_update_data()

    async def test_malformed_usage_and_models_keep_previous(self) -> None:
        coord = self._make_coordinator()
        data = await coord._async_update_data()
        self.assertEqual(data["models_total"], 3)
        self.usage_totals = "bogus"
        self.models_value = "bogus"
        coord._usage_fetched_at = time.monotonic() - 301
        coord._models_fetched_at = time.monotonic() - 3601
        data = await coord._async_update_data()
        self.assertEqual(data["usage_today"]["requests"], 3)
        self.assertEqual(data["models_total"], 3)
        # Timestamps still refresh, so malformed payloads are not
        # retried on every poll.
        self.calls.clear()
        await coord._async_update_data()
        self.assertNotIn(("json", "/admin/api/usage?range=today"), self.calls)
        self.assertNotIn(("json", "/admin/api/models"), self.calls)

    async def test_device_failure_retries_after_throttle(self) -> None:
        coord = self._make_coordinator()
        self.json_modes["device"] = "conn"
        data = await coord._async_update_data()
        self.assertIsNone(data["device_info"])
        device_call = ("json", "/admin/api/device-info")
        self.assertEqual(self.calls.count(device_call), 1)
        # An immediate re-poll does not retry the failed endpoint.
        await coord._async_update_data()
        self.assertEqual(self.calls.count(device_call), 1)
        # After the throttle window it retries and caches the result.
        self.json_modes["device"] = "ok"
        coord._device_info_fetched_at = time.monotonic() - 301
        data = await coord._async_update_data()
        self.assertEqual(self.calls.count(device_call), 2)
        self.assertEqual(data["device_info"]["chip_name"], "M6")

    async def test_empty_device_info_not_cached(self) -> None:
        coord = self._make_coordinator()
        self.device_value = {}
        data = await coord._async_update_data()
        self.assertIsNone(data["device_info"])
        self.assertIsNone(coord._device_info_data)
        self.calls.clear()
        await coord._async_update_data()
        self.assertNotIn(("json", "/admin/api/device-info"), self.calls)
        self.device_value = {"chip_name": "M6"}
        coord._device_info_fetched_at = time.monotonic() - 301
        data = await coord._async_update_data()
        self.assertEqual(data["device_info"], {"chip_name": "M6"})

    async def test_session_failure_keeps_successful_throttled_results(self) -> None:
        coord = self._make_coordinator()
        self.stats_modes["session"] = "conn"
        with self.assertRaises(coord_module.UpdateFailed):
            await coord._async_update_data()
        self.assertEqual(coord._alltime_data["scope"], "alltime")
        self.assertEqual(coord._device_info_data["chip_name"], "M6")
        self.assertEqual(coord._models_total, 3)
        self.assertEqual(coord._usage_today_data["requests"], 3)
        self.assertEqual(
            coord._settings_data["scheduler"]["max_concurrent_requests"], 4
        )
        self.calls.clear()
        with self.assertRaises(coord_module.UpdateFailed):
            await coord._async_update_data()
        self.assertEqual(self.calls, [("stats", "session")])

    async def test_action_waits_for_in_flight_poll_before_invalidating(self) -> None:
        coord = self._make_coordinator()
        started = asyncio.Event()
        release = asyncio.Event()
        orig_stats = self._fake_stats

        async def blocking_stats(hass, connection, scope="session"):
            if scope == "session":
                started.set()
                await release.wait()
            return await orig_stats(hass, connection, scope)

        coord_module.async_fetch_stats = blocking_stats

        class FakeResp:
            status = 200
            request_info = None
            history = ()

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            def raise_for_status(self) -> None:
                pass

        class FakeSession:
            def post(self_, url, **kwargs):
                return FakeResp()

        orig_session = coord_module.async_get_clientsession
        coord_module.async_get_clientsession = lambda hass: FakeSession()
        self.addCleanup(
            setattr,
            coord_module,
            "async_get_clientsession",
            orig_session,
        )

        poll = asyncio.create_task(coord._async_update_data())
        await started.wait()
        post = asyncio.create_task(coord.async_post("/admin/api/reload"))
        await asyncio.sleep(0)
        self.assertFalse(post.done())
        release.set()
        await asyncio.gather(poll, post)
        self.assertEqual(coord._alltime_fetched_at, float("-inf"))
        self.assertEqual(coord._models_fetched_at, float("-inf"))


class DiagnosticsTests(unittest.IsolatedAsyncioTestCase):
    async def test_redacts_secrets(self) -> None:
        from custom_components.omlx import diagnostics as diag_module

        coord = types.SimpleNamespace(
            data={
                "device_info": {"owner_hash": "abc"},
                "models_total": 10,
                "avg_generation_tps": float("inf"),
                "nested_list": [float("nan"), {"deep": float("-inf")}],
            }
        )
        hass = types.SimpleNamespace(data={"omlx": {"e1": coord}})
        entry = types.SimpleNamespace(
            entry_id="e1",
            data={
                "host": "h",
                "port": 8000,
                "api_key": "secret",
                "owner_hash": "xyz",
            },
        )
        out = await diag_module.async_get_config_entry_diagnostics(hass, entry)
        self.assertEqual(out["config_entry"]["api_key"], "**REDACTED**")
        self.assertEqual(out["config_entry"]["owner_hash"], "**REDACTED**")
        self.assertEqual(
            out["stats"]["device_info"]["owner_hash"], "**REDACTED**"
        )
        self.assertIsNone(out["stats"]["avg_generation_tps"])
        self.assertEqual(
            out["stats"]["nested_list"], [None, {"deep": None}]
        )
        self.assertEqual(set(out), {"config_entry", "stats"})

    async def test_missing_coordinator(self) -> None:
        from custom_components.omlx import diagnostics as diag_module

        hass = types.SimpleNamespace(data={})
        entry = types.SimpleNamespace(entry_id="e1", data={"host": "h"})
        out = await diag_module.async_get_config_entry_diagnostics(hass, entry)
        self.assertEqual(out["stats"], {})


class ConfigFlowTests(unittest.IsolatedAsyncioTestCase):
    """Behavioral tests for the user/reconfigure/reauth flow steps."""

    def setUp(self) -> None:
        from custom_components.omlx import config_flow as cf_module

        self.cf = cf_module
        self.calls: list[tuple] = []
        self.fetch_error: Exception | None = None

        async def fake_fetch(hass, connection, scope="session"):
            self.calls.append(
                (
                    connection.host,
                    connection.port,
                    connection.api_key,
                    connection.use_https,
                    connection.verify_ssl,
                )
            )
            if self.fetch_error is not None:
                raise self.fetch_error
            return {}

        self._orig_fetch = cf_module.async_fetch_stats
        cf_module.async_fetch_stats = fake_fetch
        self.addCleanup(
            setattr, cf_module, "async_fetch_stats", self._orig_fetch
        )

        entry = types.SimpleNamespace(
            entry_id="e1",
            data={"host": "192.168.1.70", "port": 8000, "api_key": "k1"},
            options={"chat_model": "old-opt", "update_interval": 30},
        )
        manager = types.SimpleNamespace(
            async_get_entry=lambda eid: entry if eid == "e1" else None,
            async_entry_for_domain_unique_id=lambda domain, uid: None,
        )
        self.hass = types.SimpleNamespace(config_entries=manager)
        self.entry_data = dict(entry.data)

    def _make_flow(self, entry_id: str = "e1"):
        flow = self.cf.OMLXConfigFlow()
        flow.hass = self.hass
        flow.context = {"entry_id": entry_id}
        return flow

    async def test_user_step_https_and_pasted_port(self) -> None:
        flow = self._make_flow()
        result = await flow.async_step_user(
            {
                "host": "proxy.local:8443",
                "port": 8000,
                "api_key": "k",
                "use_https": True,
                "verify_ssl": False,
            }
        )
        self.assertEqual(result["type"], "create_entry")
        self.assertEqual(
            result["data"],
            {
                "host": "proxy.local",
                "port": 8443,
                "api_key": "k",
                "use_https": True,
                "verify_ssl": False,
                "chat_model": "",
            },
        )
        self.assertEqual(self.calls, [("proxy.local", 8443, "k", True, False)])

    async def test_user_step_explicit_port_beats_pasted_port(self) -> None:
        flow = self._make_flow()
        result = await flow.async_step_user(
            {"host": "proxy.local:8443", "port": 9000, "api_key": "k"}
        )
        self.assertEqual(result["data"]["host"], "proxy.local")
        self.assertEqual(result["data"]["port"], 9000)
        self.assertEqual(
            self.calls, [("proxy.local", 9000, "k", False, True)]
        )

    async def test_user_step_pasted_https_url_infers_https(self) -> None:
        flow = self._make_flow()
        result = await flow.async_step_user(
            {"host": "HTTPS://Proxy.Local:8443", "port": 8000, "api_key": "k"}
        )
        self.assertEqual(result["type"], "create_entry")
        self.assertEqual(result["data"]["host"], "proxy.local")
        self.assertEqual(result["data"]["port"], 8443)
        self.assertTrue(result["data"]["use_https"])
        self.assertEqual(
            self.calls, [("proxy.local", 8443, "k", True, True)]
        )

    async def test_user_step_pasted_http_url_disables_https(self) -> None:
        flow = self._make_flow()
        result = await flow.async_step_user(
            {
                "host": "HTTP://Proxy.Local:8443",
                "port": 8000,
                "api_key": "k",
                "use_https": True,
            }
        )
        self.assertEqual(result["type"], "create_entry")
        self.assertEqual(result["data"]["host"], "proxy.local")
        self.assertEqual(result["data"]["port"], 8443)
        self.assertFalse(result["data"]["use_https"])
        self.assertEqual(
            self.calls, [("proxy.local", 8443, "k", False, True)]
        )

    async def test_user_step_defaults(self) -> None:
        flow = self._make_flow()
        result = await flow.async_step_user(
            {"host": "h", "port": 8000, "api_key": ""}
        )
        self.assertFalse(result["data"]["use_https"])
        self.assertTrue(result["data"]["verify_ssl"])

    async def test_user_step_invalid_host_no_fetch(self) -> None:
        flow = self._make_flow()
        result = await flow.async_step_user(
            {"host": "  ", "port": 8000, "api_key": "k"}
        )
        self.assertEqual(result["type"], "form")
        self.assertEqual(result["errors"], {"base": "invalid_host"})
        self.assertEqual(self.calls, [])

    async def test_user_step_auth_error(self) -> None:
        self.fetch_error = sys.modules["aiohttp"].ClientResponseError(status=401)
        flow = self._make_flow()
        result = await flow.async_step_user(
            {"host": "h", "port": 8000, "api_key": "bad"}
        )
        self.assertEqual(result["errors"], {"base": "invalid_auth"})

    async def test_user_step_403_is_invalid_auth(self) -> None:
        self.fetch_error = sys.modules["aiohttp"].ClientResponseError(status=403)
        flow = self._make_flow()
        result = await flow.async_step_user(
            {"host": "h", "port": 8000, "api_key": "bad"}
        )
        self.assertEqual(result["errors"], {"base": "invalid_auth"})

    async def test_user_step_http_500_is_cannot_connect(self) -> None:
        self.fetch_error = sys.modules["aiohttp"].ClientResponseError(status=500)
        flow = self._make_flow()
        result = await flow.async_step_user(
            {"host": "h", "port": 8000, "api_key": "k"}
        )
        self.assertEqual(result["errors"], {"base": "cannot_connect"})

    async def test_user_step_connection_error_is_cannot_connect(self) -> None:
        self.fetch_error = sys.modules["aiohttp"].ClientConnectionError("down")
        flow = self._make_flow()
        result = await flow.async_step_user(
            {"host": "h", "port": 8000, "api_key": "k"}
        )
        self.assertEqual(result["errors"], {"base": "cannot_connect"})

    async def test_user_step_timeout_is_cannot_connect(self) -> None:
        self.fetch_error = TimeoutError("slow")
        flow = self._make_flow()
        result = await flow.async_step_user(
            {"host": "h", "port": 8000, "api_key": "k"}
        )
        self.assertEqual(result["errors"], {"base": "cannot_connect"})

    async def test_user_step_initial_form(self) -> None:
        flow = self._make_flow()
        result = await flow.async_step_user(None)
        self.assertEqual(result["type"], "form")
        self.assertEqual(result["step_id"], "user")
        self.assertEqual(self.calls, [])

    async def test_user_step_duplicate_aborts(self) -> None:
        self.hass.config_entries.async_entry_for_domain_unique_id = (
            lambda domain, uid: types.SimpleNamespace(entry_id="other")
        )
        flow = self._make_flow()
        abort_flow = sys.modules["homeassistant.config_entries"].AbortFlow
        with self.assertRaises(abort_flow) as ctx:
            await flow.async_step_user(
                {"host": "h", "port": 8000, "api_key": "k"}
            )
        self.assertEqual(ctx.exception.reason, "already_configured")
        self.assertEqual(self.calls, [])

    async def test_reconfigure_missing_entry_aborts(self) -> None:
        flow = self._make_flow(entry_id="missing")
        result = await flow.async_step_reconfigure()
        self.assertEqual(result["type"], "abort")
        self.assertEqual(result["reason"], "reconfigure_failed")
        self.assertEqual(self.calls, [])

    async def test_reconfigure_invalid_host_shows_error(self) -> None:
        flow = self._make_flow()
        await flow.async_step_reconfigure(None)
        result = await flow.async_step_reconfigure(
            {"host": "  ", "port": 8000, "api_key": "k"}
        )
        self.assertEqual(result["type"], "form")
        self.assertEqual(result["errors"], {"base": "invalid_host"})
        self.assertEqual(self.calls, [])

    async def test_reconfigure_auth_error_shows_error(self) -> None:
        self.fetch_error = sys.modules["aiohttp"].ClientResponseError(status=401)
        flow = self._make_flow()
        await flow.async_step_reconfigure(None)
        result = await flow.async_step_reconfigure(
            {"host": "10.0.0.9", "port": 8000, "api_key": "bad"}
        )
        self.assertEqual(result["type"], "form")
        self.assertEqual(result["errors"], {"base": "invalid_auth"})
        self.assertEqual(len(self.calls), 1)

    async def test_reconfigure_conflict_aborts(self) -> None:
        self.hass.config_entries.async_entry_for_domain_unique_id = (
            lambda domain, uid: types.SimpleNamespace(entry_id="other")
        )
        flow = self._make_flow()
        await flow.async_step_reconfigure(None)
        result = await flow.async_step_reconfigure(
            {"host": "10.0.0.9", "port": 8000, "api_key": "k9"}
        )
        self.assertEqual(result["type"], "abort")
        self.assertEqual(result["reason"], "already_configured")
        self.assertEqual(self.calls, [])

    async def test_reconfigure_suggests_data_chat_model_without_options(
        self,
    ) -> None:
        self.hass.config_entries.async_get_entry = lambda eid: (
            types.SimpleNamespace(
                entry_id="e1",
                data={
                    "host": "h",
                    "port": 8000,
                    "api_key": "k",
                    "chat_model": "data-model",
                },
                options={},
            )
        )
        flow = self._make_flow()
        result = await flow.async_step_reconfigure(None)
        self.assertEqual(
            result["data_schema"]["suggested"]["chat_model"], "data-model"
        )

    async def test_reconfigure_old_ha_first_call_shows_form(self) -> None:
        flow = self._make_flow()
        result = await flow.async_step_reconfigure(dict(self.entry_data))
        self.assertEqual(result["type"], "form")
        self.assertEqual(result["step_id"], "reconfigure")
        self.assertEqual(self.calls, [])
        # Suggested chat model reflects the effective (options) value.
        self.assertEqual(
            result["data_schema"]["suggested"]["chat_model"], "old-opt"
        )
        result = await flow.async_step_reconfigure(
            {"host": "10.0.0.9", "port": 8000, "api_key": "k9"}
        )
        self.assertEqual(result["type"], "abort")
        self.assertEqual(result["reason"], "reconfigure_successful")
        _, update = flow._updates[-1]
        self.assertEqual(update["data"]["host"], "10.0.0.9")
        self.assertEqual(update["unique_id"], "10.0.0.9:8000")
        self.assertEqual(update["title"], "10.0.0.9:8000")
        # Reconfigure clears the text-entity override, keeps other options.
        self.assertEqual(update["options"], {"update_interval": 30})

    async def test_reconfigure_new_ha_first_call_none(self) -> None:
        flow = self._make_flow()
        result = await flow.async_step_reconfigure(None)
        self.assertEqual(result["type"], "form")
        self.assertEqual(self.calls, [])

    async def test_reconfigure_pasted_port_overrides_stored_port(self) -> None:
        flow = self._make_flow()
        flow._get_entry().data["port"] = 9000
        await flow.async_step_reconfigure(None)
        result = await flow.async_step_reconfigure(
            {"host": "new.local:8443", "port": 9000, "api_key": "k"}
        )
        self.assertEqual(result["type"], "abort")
        _, update = flow._updates[-1]
        self.assertEqual(update["data"]["host"], "new.local")
        self.assertEqual(update["data"]["port"], 8443)
        self.assertEqual(
            self.calls, [("new.local", 8443, "k", False, True)]
        )

    async def test_reauth_submit(self) -> None:
        flow = self._make_flow()
        result = await flow.async_step_reauth(dict(self.entry_data))
        self.assertEqual(result["type"], "form")
        self.assertEqual(result["step_id"], "reauth_confirm")
        schema = result["data_schema"]["schema"]
        schema = getattr(schema, "schema", schema)
        self.assertFalse(
            any(getattr(key, "schema", key) == "chat_model" for key in schema)
        )
        self.assertEqual(result["data_schema"]["suggested"]["api_key"], "")
        result = await flow.async_step_reauth_confirm(
            {"host": "192.168.1.70", "port": 8000, "api_key": "new"}
        )
        self.assertEqual(result["type"], "abort")
        self.assertEqual(result["reason"], "reauth_successful")
        _, update = flow._updates[-1]
        self.assertEqual(update["data"]["api_key"], "new")
        self.assertTrue(update["data"]["verify_ssl"])
        self.assertEqual(update["unique_id"], "192.168.1.70:8000")
        self.assertEqual(update["title"], "192.168.1.70:8000")

    async def test_reauth_preserves_configured_chat_model(self) -> None:
        flow = self._make_flow()
        entry = flow._get_entry()
        entry.data["chat_model"] = "data-model"
        result = await flow.async_step_reauth_confirm(
            {"host": "192.168.1.70", "port": 8000, "api_key": "new"}
        )
        self.assertEqual(result["type"], "abort")
        _, update = flow._updates[-1]
        self.assertEqual(update["data"]["chat_model"], "data-model")
        self.assertNotIn("options", update)

    async def test_reauth_confirm_invalid_auth_shows_errors(self) -> None:
        self.fetch_error = sys.modules["aiohttp"].ClientResponseError(status=401)
        flow = self._make_flow()
        result = await flow.async_step_reauth_confirm(
            {"host": "192.168.1.70", "port": 8000, "api_key": "bad"}
        )
        self.assertEqual(result["type"], "form")
        self.assertEqual(result["step_id"], "reauth_confirm")
        self.assertEqual(result["errors"], {"base": "invalid_auth"})

    async def test_reauth_confirm_invalid_host_shows_error(self) -> None:
        flow = self._make_flow()
        result = await flow.async_step_reauth_confirm(
            {"host": "  ", "port": 8000, "api_key": "new"}
        )
        self.assertEqual(result["type"], "form")
        self.assertEqual(result["step_id"], "reauth_confirm")
        self.assertEqual(result["errors"], {"base": "invalid_host"})
        self.assertEqual(result["data_schema"]["suggested"]["api_key"], "")
        self.assertEqual(self.calls, [])

    async def test_reauth_confirm_cannot_connect_shows_error(self) -> None:
        self.fetch_error = TimeoutError("slow")
        flow = self._make_flow()
        result = await flow.async_step_reauth_confirm(
            {"host": "192.168.1.70", "port": 8000, "api_key": "new"}
        )
        self.assertEqual(result["type"], "form")
        self.assertEqual(result["errors"], {"base": "cannot_connect"})

    async def test_reauth_confirm_already_configured_aborts(self) -> None:
        self.hass.config_entries.async_entry_for_domain_unique_id = (
            lambda domain, uid: types.SimpleNamespace(entry_id="other")
        )
        flow = self._make_flow()
        result = await flow.async_step_reauth_confirm(
            {"host": "192.168.1.70", "port": 8000, "api_key": "new"}
        )
        self.assertEqual(result["type"], "abort")
        self.assertEqual(result["reason"], "already_configured")

    async def test_reauth_confirm_missing_entry_aborts(self) -> None:
        flow = self._make_flow(entry_id="missing")
        result = await flow.async_step_reauth_confirm()
        self.assertEqual(result["type"], "abort")
        self.assertEqual(result["reason"], "reauth_failed")


class SensorEntityTests(unittest.TestCase):
    """Scaling, attributes and change detection for OMLXSensor."""

    @classmethod
    def setUpClass(cls) -> None:
        from custom_components.omlx import sensor as sensor_module

        cls.sensor = sensor_module

    def _make(self, key, data, last_update_success=True):
        coord = types.SimpleNamespace(
            data=data,
            last_update_success=last_update_success,
            device_info={},
        )
        desc = next(
            d
            for d in (*self.sensor.SENSORS, *self.sensor.ALLTIME_SENSORS)
            if d.key == key
        )
        ent = self.sensor.OMLXSensor.__new__(self.sensor.OMLXSensor)
        ent.coordinator = coord
        ent.entity_description = desc
        ent._last_signature = None
        writes: list[int] = []
        ent.async_write_ha_state = lambda: writes.append(1)
        return ent, coord, writes

    def test_token_scaling_session_and_alltime(self) -> None:
        data = {
            "total_tokens_served": 45008437,
            "alltime": {"total_tokens_served": 45008437},
        }
        ent, _, _ = self._make("total_tokens_served", data)
        self.assertEqual(ent.native_value, 45.008437)
        self.assertEqual(
            ent.extra_state_attributes,
            {"human_readable": "45.01 M", "raw_value": 45008437},
        )
        ent, _, _ = self._make("alltime_total_tokens_served", data)
        self.assertEqual(ent.native_value, 45.008437)
        self.assertEqual(
            ent.extra_state_attributes,
            {"human_readable": "45.01 M", "raw_value": 45008437},
        )
        ent, _, _ = self._make("total_requests", {"total_requests": 7})
        self.assertEqual(ent.native_value, 7)
        self.assertIsNone(ent.extra_state_attributes)

    def test_device_memory_multiplier_and_attribute(self) -> None:
        ent, _, _ = self._make(
            "device_memory", {"device_info": {"memory_gb": 16}}
        )
        self.assertEqual(ent.native_value, 16 * 1024**3)
        self.assertEqual(
            ent.extra_state_attributes, {"human_readable": "16.00 GiB"}
        )
        ent, _, _ = self._make("device_memory", {"device_info": {}})
        self.assertIsNone(ent.native_value)
        self.assertIsNone(ent.extra_state_attributes)

    def test_non_finite_becomes_unknown(self) -> None:
        ent, _, _ = self._make(
            "total_requests", {"total_requests": float("inf")}
        )
        self.assertIsNone(ent.native_value)
        ent, _, _ = self._make(
            "total_tokens_served", {"total_tokens_served": float("nan")}
        )
        self.assertIsNone(ent.native_value)
        self.assertIsNone(ent.extra_state_attributes)
        ent, _, _ = self._make("total_requests", {"total_requests": True})
        self.assertIsNone(ent.native_value)
        ent, _, _ = self._make(
            "total_tokens_served", {"total_tokens_served": True}
        )
        self.assertIsNone(ent.native_value)
        self.assertIsNone(ent.extra_state_attributes)
        ent, _, _ = self._make("total_requests", {"total_requests": 10**400})
        self.assertIsNone(ent.native_value)
        ent, _, _ = self._make(
            "total_tokens_served", {"total_tokens_served": 10**400}
        )
        self.assertIsNone(ent.native_value)
        self.assertIsNone(ent.extra_state_attributes)
        ent, _, _ = self._make(
            "device_memory", {"device_info": {"memory_gb": 10**400}}
        )
        self.assertIsNone(ent.native_value)
        ent, _, _ = self._make(
            "device_memory", {"device_info": {"memory_gb": 1e308}}
        )
        self.assertIsNone(ent.native_value)
        self.assertIsNone(ent.extra_state_attributes)
        ent, _, _ = self._make(
            "total_requests", {"total_requests": {"bad": 1}}
        )
        self.assertIsNone(ent.native_value)
        ent, _, _ = self._make(
            "total_tokens_served", {"total_tokens_served": "123"}
        )
        self.assertIsNone(ent.native_value)
        self.assertIsNone(ent.extra_state_attributes)

    def test_usage_and_settings_sensors(self) -> None:
        ent, _, _ = self._make(
            "usage_total_tokens", {"usage_today": {"total_tokens": 45008437}}
        )
        self.assertEqual(ent.native_value, 45.008437)
        ent, _, _ = self._make(
            "settings_max_concurrent_requests",
            {"settings": {"scheduler": {"max_concurrent_requests": 4}}},
        )
        self.assertEqual(ent.native_value, 4)

    def test_ssd_cache_free_sensor(self) -> None:
        ent, _, _ = self._make(
            "ssd_cache_free", {"ssd_cache_free_bytes": 17179869184}
        )
        self.assertEqual(ent.native_value, 17179869184)
        self.assertEqual(
            ent.extra_state_attributes, {"human_readable": "16.00 GiB"}
        )
        ent, _, _ = self._make(
            "total_prefilling_requests", {"total_prefilling_requests": 3}
        )
        self.assertEqual(ent.native_value, 3)
        ent, _, _ = self._make(
            "loaded_models", {"loaded_models_count": 2}
        )
        self.assertEqual(ent.native_value, 2)
        ent, _, _ = self._make(
            "device_chip", {"device_info": {"chip_name": "M6"}}
        )
        self.assertEqual(ent.native_value, "M6")
        self.assertIsNone(ent.extra_state_attributes)

    def test_dedup_skips_unchanged_writes(self) -> None:
        ent, coord, writes = self._make("total_requests", {"total_requests": 5})
        ent._handle_coordinator_update()
        ent._handle_coordinator_update()
        self.assertEqual(len(writes), 1)
        coord.data = {"total_requests": 6}
        ent._handle_coordinator_update()
        self.assertEqual(len(writes), 2)
        coord.last_update_success = False
        ent._handle_coordinator_update()
        self.assertEqual(len(writes), 3)


class ButtonTests(unittest.IsolatedAsyncioTestCase):
    """Press wiring for OMLXButton."""

    @classmethod
    def setUpClass(cls) -> None:
        from custom_components.omlx import button as button_module

        cls.button = button_module

    def _make_button(self, coordinator, desc=None):
        ent = self.button.OMLXButton.__new__(self.button.OMLXButton)
        ent.coordinator = coordinator
        ent.entity_description = desc or self.button.BUTTONS[0]
        return ent

    async def test_press_posts_then_refreshes(self) -> None:
        calls: list[tuple] = []

        class FakeCoord:

            async def async_post(self, path):
                calls.append(("post", path))

            async def async_refresh(self):
                calls.append(("refresh",))

        for desc in self.button.BUTTONS:
            ent = self._make_button(FakeCoord(), desc)
            calls.clear()
            await ent.async_press()
            self.assertEqual(calls, [("post", desc.path), ("refresh",)])

    async def test_press_failure_propagates_without_refresh(self) -> None:
        calls: list[tuple] = []

        class FailCoord:

            async def async_post(self, path):
                raise RuntimeError("boom")

            async def async_refresh(self):
                calls.append(("refresh",))

        ent = self._make_button(FailCoord())
        with self.assertRaises(RuntimeError):
            await ent.async_press()
        self.assertEqual(calls, [])


class NumberEntityTests(unittest.IsolatedAsyncioTestCase):
    """Interval initialization and change wiring for the number entity."""

    @classmethod
    def setUpClass(cls) -> None:
        from custom_components.omlx import number as number_module

        cls.number = number_module

    def _make(self, coordinator, entry, desc=None):
        ent = self.number.OMLXUpdateIntervalNumber(
            coordinator, entry, desc or self.number.NUMBERS[0]
        )
        self.writes: list[int] = []
        ent.async_write_ha_state = lambda: self.writes.append(1)
        updates: list[tuple] = []
        ent.hass = types.SimpleNamespace(
            config_entries=types.SimpleNamespace(
                async_update_entry=lambda e, options=None: updates.append(
                    (e, options)
                )
            )
        )
        return ent, updates

    def _coordinator(self):
        class FakeCoordinator:
            def __init__(self) -> None:
                self.device_info = {}
                self.last_update_success = True
                self.interval_calls: list[int] = []
                self.loaded_calls: list[int] = []
                self.refresh_calls = 0

            def set_update_interval(self, seconds) -> None:
                self.interval_calls.append(seconds)

            def set_loaded_update_interval(self, seconds) -> None:
                self.loaded_calls.append(seconds)

            async def async_request_refresh(self) -> None:
                self.refresh_calls += 1

        return FakeCoordinator()

    def test_initial_value_from_options(self) -> None:
        entry = types.SimpleNamespace(entry_id="e1", options={"update_interval": 42})
        ent, _ = self._make(self._coordinator(), entry)
        self.assertEqual(ent.native_value, 42)

    def test_initial_value_default_and_clamped(self) -> None:
        entry = types.SimpleNamespace(entry_id="e1", options={})
        ent, _ = self._make(self._coordinator(), entry)
        self.assertEqual(ent.native_value, 15)
        entry = types.SimpleNamespace(
            entry_id="e1", options={"update_interval": 99999}
        )
        ent, _ = self._make(self._coordinator(), entry)
        self.assertEqual(ent.native_value, 3600)

    async def test_set_value_persists_applies_and_refreshes(self) -> None:
        coord = self._coordinator()
        entry = types.SimpleNamespace(entry_id="e1", options={})
        ent, updates = self._make(coord, entry)
        await ent.async_set_native_value(7.9)
        self.assertEqual(coord.interval_calls, [7])
        self.assertEqual(updates[0][1], {"update_interval": 7})
        self.assertEqual(ent.native_value, 7)
        self.assertEqual(coord.refresh_calls, 1)
        self.assertEqual(len(self.writes), 1)
        ent._handle_coordinator_update()
        self.assertEqual(len(self.writes), 1)


    async def test_loaded_number_wiring(self) -> None:
        coord = self._coordinator()
        entry = types.SimpleNamespace(
            entry_id="e1", options={"loaded_update_interval": 9}
        )
        ent, updates = self._make(coord, entry, self.number.NUMBERS[1])
        self.assertEqual(ent.native_value, 9)
        await ent.async_set_native_value(3)
        self.assertEqual(coord.loaded_calls, [3])
        self.assertEqual(coord.interval_calls, [])
        self.assertEqual(updates[0][1], {"loaded_update_interval": 3})

    def test_dedup_skips_unchanged_writes(self) -> None:
        coord = self._coordinator()
        entry = types.SimpleNamespace(entry_id="e1", options={})
        ent, _ = self._make(coord, entry)
        ent._handle_coordinator_update()
        ent._handle_coordinator_update()
        self.assertEqual(len(self.writes), 1)
        ent._attr_native_value = 42
        ent._handle_coordinator_update()
        self.assertEqual(len(self.writes), 2)
        coord.last_update_success = False
        ent._handle_coordinator_update()
        self.assertEqual(len(self.writes), 3)


class AsyncPostTests(unittest.IsolatedAsyncioTestCase):
    """Error mapping and TLS kwargs for coordinator.async_post."""

    def setUp(self) -> None:
        self.post_calls: list[tuple] = []
        self.mode = "ok"
        test_case = self

        class FakeResp:
            request_info = None
            history = ()

            def __init__(self) -> None:
                self.status = {"401": 401, "500": 500, "302": 302}.get(
                    test_case.mode, 200
                )

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            def raise_for_status(self) -> None:
                if test_case.mode in ("401", "500"):
                    raise sys.modules["aiohttp"].ClientResponseError(
                        status=self.status
                    )

        class FakeSession:
            def post(self_, url, **kwargs):
                test_case.post_calls.append((url, kwargs))
                if test_case.mode == "conn":
                    raise sys.modules["aiohttp"].ClientConnectionError("down")
                return FakeResp()

        self._orig_get_session = coord_module.async_get_clientsession
        coord_module.async_get_clientsession = lambda hass: FakeSession()
        self.addCleanup(
            setattr,
            coord_module,
            "async_get_clientsession",
            self._orig_get_session,
        )

    def _make_coord(self, use_https=True, verify_ssl=False):
        coord = coord_module.OMLXDataUpdateCoordinator.__new__(
            coord_module.OMLXDataUpdateCoordinator
        )
        coord.hass = object()
        coord.host = "h"
        coord.port = 8443
        coord.api_key = "k"
        coord.use_https = use_https
        coord.verify_ssl = verify_ssl
        coord._alltime_fetched_at = time.monotonic()
        coord._models_fetched_at = time.monotonic()
        coord._update_lock = asyncio.Lock()
        return coord

    async def test_post_success_ssl_kwarg(self) -> None:
        coord = self._make_coord(use_https=True, verify_ssl=False)
        await coord.async_post("/admin/api/reload")
        url, kwargs = self.post_calls[-1]
        self.assertTrue(url.startswith("https://h:8443/"))
        self.assertIs(kwargs["ssl"], False)
        self.assertIs(kwargs["allow_redirects"], False)
        self.assertEqual(kwargs["timeout"].total, 30)
        # Successful action invalidates throttled endpoints for next refresh.
        self.assertEqual(coord._alltime_fetched_at, float("-inf"))
        self.assertEqual(coord._models_fetched_at, float("-inf"))

    async def test_post_redirect_error(self) -> None:
        coord = self._make_coord(use_https=False)
        self.mode = "302"
        error = sys.modules["homeassistant.exceptions"].HomeAssistantError
        with self.assertRaises(error) as ctx:
            await coord.async_post("/admin/api/reload")
        self.assertIn("oMLX action failed (HTTP 302)", str(ctx.exception))
        self.assertNotEqual(coord._alltime_fetched_at, float("-inf"))
        self.assertNotEqual(coord._models_fetched_at, float("-inf"))

    async def test_post_auth_error(self) -> None:
        coord = self._make_coord(use_https=False)
        self.mode = "401"
        error = sys.modules["homeassistant.exceptions"].HomeAssistantError
        with self.assertRaises(error) as ctx:
            await coord.async_post("/admin/api/reload")
        self.assertIn("Authentication failed", str(ctx.exception))
        # Failed action must not invalidate the throttles.
        self.assertNotEqual(coord._alltime_fetched_at, float("-inf"))
        self.assertNotEqual(coord._models_fetched_at, float("-inf"))

    async def test_post_http_500_error(self) -> None:
        coord = self._make_coord(use_https=False)
        self.mode = "500"
        error = sys.modules["homeassistant.exceptions"].HomeAssistantError
        with self.assertRaises(error) as ctx:
            await coord.async_post("/admin/api/reload")
        self.assertIn("oMLX action failed (HTTP 500)", str(ctx.exception))
        self.assertNotEqual(coord._alltime_fetched_at, float("-inf"))
        self.assertNotEqual(coord._models_fetched_at, float("-inf"))

    async def test_post_connection_error(self) -> None:
        coord = self._make_coord(use_https=False)
        self.mode = "conn"
        error = sys.modules["homeassistant.exceptions"].HomeAssistantError
        with self.assertRaises(error) as ctx:
            await coord.async_post("/admin/api/reload")
        self.assertIn("Could not reach", str(ctx.exception))


class ConversationEntityTests(unittest.IsolatedAsyncioTestCase):
    """Streaming tool-calling loop for the conversation agent."""

    @classmethod
    def setUpClass(cls) -> None:
        from custom_components.omlx import conversation as conv_module

        cls.conv = conv_module
        cls.content_types = sys.modules["homeassistant.components.conversation"]
        cls.llm_types = sys.modules["homeassistant.helpers.llm"]

    def _make_entity(self, coordinator):
        ent = self.conv.OMLXConversationEntity.__new__(
            self.conv.OMLXConversationEntity
        )
        ent.coordinator = coordinator
        ent._config_entry = types.SimpleNamespace(entry_id="e1")
        ent.entity_id = "conversation.omlx_test"
        return ent

    def _fake_chat_log(self, tools):
        content_types = self.content_types
        llm_types = self.llm_types

        class FakeLLMAPI:
            custom_serializer = None

            def __init__(self) -> None:
                self.tools = tools
                self.calls: list = []

            async def async_call_tool(self, tool_input):
                self.calls.append(tool_input)
                return llm_types.ToolResult(data={"state": "on"}, error=False)

        class FakeChatLog:
            def __init__(self) -> None:
                self.content = [
                    content_types.SystemContent(content="You are helpful."),
                    content_types.UserContent(content="turn on the light"),
                ]
                self.llm_api = FakeLLMAPI()
                self.provided = None

            @property
            def unresponded_tool_results(self) -> bool:
                return bool(self.content) and isinstance(
                    self.content[-1], content_types.ToolResultContent
                )

            async def async_provide_llm_data(
                self, llm_context, hass_api, prompt, extra_system_prompt
            ) -> None:
                self.provided = (llm_context, hass_api, prompt, extra_system_prompt)

            async def async_add_assistant_content(self, content):
                self.content.append(content)
                for tool_call in content.tool_calls or []:
                    result = await self.llm_api.async_call_tool(tool_call)
                    tool_result = content_types.ToolResultContent(
                        agent_id=content.agent_id,
                        tool_call_id=tool_call.id,
                        tool_name=tool_call.tool_name,
                        result=result,
                    )
                    self.content.append(tool_result)
                    yield tool_result

            async def async_add_delta_content_stream(self, agent_id, stream):
                text = ""
                tool_calls = []
                async for delta in stream:
                    text += delta.get("content") or ""
                    tool_calls.extend(delta.get("tool_calls") or [])
                assistant = content_types.AssistantContent(
                    agent_id=agent_id,
                    content=text,
                    tool_calls=tool_calls or None,
                )
                async for tool_result in self.async_add_assistant_content(
                    assistant
                ):
                    yield tool_result

        return FakeChatLog()

    async def test_tool_call_loop(self) -> None:
        tool_input_cls = self.llm_types.ToolInput
        scripted_streams = [
            [
                {"content": "Turning it on. "},
                {
                    "tool_calls": [
                        tool_input_cls(
                            id="call-1",
                            tool_name="light.turn_on",
                            tool_args={"entity_id": "light.kitchen"},
                        )
                    ]
                },
            ],
            [{"content": "Done, the light is on."}],
        ]
        chat_calls: list[tuple] = []

        class FakeCoordinator:
            def conversation_model(self):
                return "test-model"

            async def async_chat_stream(self, model, messages, tools):
                chat_calls.append((model, messages, tools))
                for delta in scripted_streams.pop(0):
                    yield delta

        tool_param = types.SimpleNamespace(
            name="light.turn_on",
            description="Turn on a light",
            parameters=object(),
        )
        chat_log = self._fake_chat_log([tool_param])
        ent = self._make_entity(FakeCoordinator())
        user_input = types.SimpleNamespace(
            text="turn on the light",
            extra_system_prompt=None,
            as_llm_context=lambda domain: ("ctx", domain),
        )

        result = await ent._async_handle_message(user_input, chat_log)

        self.assertEqual(result["speech"], "Done, the light is on.")
        self.assertEqual(chat_log.provided[1], "assist")
        self.assertTrue(ent._attr_supports_streaming)
        self.assertEqual(len(chat_calls), 2)
        first_tools = chat_calls[0][2]
        self.assertEqual(first_tools[0]["function"]["name"], "light.turn_on")
        self.assertNotIn("oneOf", first_tools[0]["function"]["parameters"])
        second_messages = chat_calls[1][1]
        tool_messages = [m for m in second_messages if m["role"] == "tool"]
        self.assertEqual(len(tool_messages), 1)
        self.assertEqual(tool_messages[0]["tool_call_id"], "call-1")
        self.assertIn('"state": "on"', tool_messages[0]["content"])
        called = chat_log.llm_api.calls
        self.assertEqual(len(called), 1)
        self.assertEqual(called[0].tool_name, "light.turn_on")
        self.assertEqual(called[0].tool_args, {"entity_id": "light.kitchen"})
        self.assertEqual(called[0].id, "call-1")

    def test_control_feature_enabled(self) -> None:
        feature = sys.modules[
            "homeassistant.components.conversation"
        ].ConversationEntityFeature
        self.assertEqual(
            self.conv.OMLXConversationEntity._attr_supported_features,
            feature.CONTROL,
        )

    async def test_user_attachments_become_image_parts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "img.png"
            path.write_bytes(b"\x89PNGdata")
            sent = types.SimpleNamespace(mime_type="image/png", path=path)
            missing = types.SimpleNamespace(
                mime_type="image/png", path=path.with_name("nope.png")
            )
            chat_log = types.SimpleNamespace(
                content=[
                    self.content_types.UserContent(
                        content="what is this?", attachments=[sent]
                    ),
                    self.content_types.UserContent(
                        content="missing file", attachments=[missing]
                    ),
                    self.content_types.UserContent(content="plain"),
                ]
            )
            messages = await self.conv._messages_from_chat_log(chat_log)
        first = messages[0]["content"]
        self.assertEqual(first[0], {"type": "text", "text": "what is this?"})
        url = first[1]["image_url"]["url"]
        self.assertTrue(url.startswith("data:image/png;base64,"))
        self.assertEqual(
            base64.b64decode(url.split(",", 1)[1]), b"\x89PNGdata"
        )
        self.assertEqual(
            messages[1]["content"],
            [{"type": "text", "text": "missing file"}],
        )
        self.assertEqual(messages[2], {"role": "user", "content": "plain"})

    async def test_attachment_cache_avoids_rereads(self) -> None:
        class CountingPath:
            def __init__(self) -> None:
                self.reads = 0

            def read_bytes(self) -> bytes:
                self.reads += 1
                return b"\x89PNGdata"

        counting = CountingPath()
        sent = types.SimpleNamespace(mime_type="image/png", path=counting)
        chat_log = types.SimpleNamespace(
            content=[
                self.content_types.UserContent(
                    content="look", attachments=[sent]
                )
            ]
        )
        cache: dict = {}
        first = await self.conv._messages_from_chat_log(chat_log, cache)
        second = await self.conv._messages_from_chat_log(chat_log, cache)
        self.assertEqual(first, second)
        self.assertEqual(counting.reads, 1)
        await self.conv._messages_from_chat_log(chat_log)
        self.assertEqual(counting.reads, 2)

    async def test_oversized_image_attachment_is_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "big.png"
            path.write_bytes(b"12345678")
            sent = types.SimpleNamespace(mime_type="image/png", path=path)
            chat_log = types.SimpleNamespace(
                content=[
                    self.content_types.UserContent(
                        content="big", attachments=[sent]
                    ),
                    self.content_types.UserContent(
                        content="", attachments=[sent]
                    ),
                ]
            )
            orig = self.conv.MAX_ATTACHMENT_BYTES
            self.conv.MAX_ATTACHMENT_BYTES = 4
            self.addCleanup(
                setattr, self.conv, "MAX_ATTACHMENT_BYTES", orig
            )
            messages = await self.conv._messages_from_chat_log(chat_log)
        self.assertEqual(
            messages[0]["content"], [{"type": "text", "text": "big"}]
        )
        self.assertEqual(messages[1], {"role": "user", "content": ""})

    async def test_empty_image_attachment_is_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "empty.png"
            path.write_bytes(b"")
            sent = types.SimpleNamespace(mime_type="image/png", path=path)
            chat_log = types.SimpleNamespace(
                content=[
                    self.content_types.UserContent(
                        content="empty", attachments=[sent]
                    )
                ]
            )
            messages = await self.conv._messages_from_chat_log(chat_log)
        self.assertEqual(
            messages[0]["content"], [{"type": "text", "text": "empty"}]
        )

    async def test_no_model_available(self) -> None:
        class FakeCoordinator:
            def conversation_model(self):
                return None

            async def async_chat_stream(self, model, messages, tools):
                raise AssertionError("must not be called")
                yield  # pragma: no cover

        chat_log = self._fake_chat_log([])
        ent = self._make_entity(FakeCoordinator())
        user_input = types.SimpleNamespace(
            text="hi",
            extra_system_prompt=None,
            as_llm_context=lambda domain: ("ctx", domain),
        )
        error = sys.modules["homeassistant.exceptions"].HomeAssistantError
        with self.assertRaises(error):
            await ent._async_handle_message(user_input, chat_log)

    async def test_messages_from_chat_log_serialization(self) -> None:
        tool_call = types.SimpleNamespace(
            id="call-1",
            tool_name="light.turn_on",
            tool_args={"entity_id": "light.x"},
        )
        chat_log = types.SimpleNamespace(
            content=[
                self.content_types.SystemContent(content="sys"),
                self.content_types.UserContent(content="hi"),
                self.content_types.AssistantContent(
                    agent_id="a1", content="", tool_calls=[tool_call]
                ),
                self.content_types.ToolResultContent(
                    agent_id="a1",
                    tool_call_id="call-1",
                    tool_name="light.turn_on",
                    result=types.SimpleNamespace(data={"state": "on"}),
                ),
            ]
        )
        messages = await self.conv._messages_from_chat_log(chat_log)
        self.assertEqual(messages[0], {"role": "system", "content": "sys"})
        self.assertEqual(messages[1], {"role": "user", "content": "hi"})
        assistant = messages[2]
        self.assertEqual(assistant["role"], "assistant")
        self.assertEqual(assistant["content"], "")
        call = assistant["tool_calls"][0]
        self.assertEqual(call["id"], "call-1")
        self.assertEqual(call["type"], "function")
        self.assertEqual(call["function"]["name"], "light.turn_on")
        self.assertEqual(
            json.loads(call["function"]["arguments"]),
            {"entity_id": "light.x"},
        )
        tool = messages[3]
        self.assertEqual(tool["role"], "tool")
        self.assertEqual(tool["tool_call_id"], "call-1")
        self.assertEqual(json.loads(tool["content"]), {"state": "on"})

    async def test_old_ha_tool_result_shape(self) -> None:
        chat_log = types.SimpleNamespace(
            content=[
                self.content_types.ToolResultContent(
                    agent_id="a1",
                    tool_call_id="call-1",
                    tool_name="light.turn_on",
                    tool_result={"state": "on"},
                )
            ]
        )
        messages = await self.conv._messages_from_chat_log(chat_log)
        self.assertEqual(messages[0]["role"], "tool")
        self.assertEqual(json.loads(messages[0]["content"]), {"state": "on"})

    async def test_tool_result_error_flag_forwarded(self) -> None:
        result = self.llm_types.ToolResult(data={"state": "off"}, error=True)
        chat_log = types.SimpleNamespace(
            content=[
                self.content_types.ToolResultContent(
                    agent_id="a1",
                    tool_call_id="call-1",
                    tool_name="light.turn_on",
                    result=result,
                ),
                self.content_types.ToolResultContent(
                    agent_id="a1",
                    tool_call_id="call-2",
                    tool_name="light.turn_on",
                    result=self.llm_types.ToolResult(
                        data={"error": "denied"}, error=True
                    ),
                ),
            ]
        )
        messages = await self.conv._messages_from_chat_log(chat_log)
        self.assertEqual(
            json.loads(messages[0]["content"]),
            {"state": "off", "error": True},
        )
        self.assertEqual(
            json.loads(messages[1]["content"]), {"error": "denied"}
        )

    async def test_converse_error_returns_error_result(self) -> None:
        class FakeCoordinator:
            def conversation_model(self):
                raise AssertionError("must not be called")

            async def async_chat_stream(self, model, messages, tools):
                raise AssertionError("must not be called")
                yield  # pragma: no cover

        chat_log = self._fake_chat_log([])
        error_cls = self.content_types.ConverseError

        async def failing_provide(*args):
            raise error_cls("boom")

        chat_log.async_provide_llm_data = failing_provide
        ent = self._make_entity(FakeCoordinator())
        user_input = types.SimpleNamespace(
            text="hi",
            extra_system_prompt=None,
            as_llm_context=lambda domain: ("ctx", domain),
        )
        result = await ent._async_handle_message(user_input, chat_log)
        self.assertEqual(result, {"type": "error_result", "speech": "boom"})

    async def test_no_llm_api_sends_no_tools(self) -> None:
        chat_calls: list[tuple] = []

        class FakeCoordinator:
            def conversation_model(self):
                return "test-model"

            async def async_chat_stream(self, model, messages, tools):
                chat_calls.append((model, messages, tools))
                yield {"content": "Hi"}

        chat_log = self._fake_chat_log([])
        chat_log.llm_api = None
        ent = self._make_entity(FakeCoordinator())
        user_input = types.SimpleNamespace(
            text="hi",
            extra_system_prompt=None,
            as_llm_context=lambda domain: ("ctx", domain),
        )
        result = await ent._async_handle_message(user_input, chat_log)
        self.assertEqual(result["speech"], "Hi")
        self.assertEqual(chat_calls[0][2], [])
        self.assertEqual(
            [message["role"] for message in chat_calls[0][1]],
            ["system", "user"],
        )

    async def test_tool_loop_stops_at_max_iterations(self) -> None:
        tool_input_cls = self.llm_types.ToolInput
        calls: list[tuple] = []

        class FakeCoordinator:
            def conversation_model(self):
                return "test-model"

            async def async_chat_stream(self, model, messages, tools):
                calls.append((model, messages, tools))
                yield {
                    "tool_calls": [
                        tool_input_cls(
                            id=f"call-{len(calls)}",
                            tool_name="light.turn_on",
                            tool_args={},
                        )
                    ]
                }

        chat_log = self._fake_chat_log([])
        ent = self._make_entity(FakeCoordinator())
        user_input = types.SimpleNamespace(
            text="turn it on",
            extra_system_prompt=None,
            as_llm_context=lambda domain: ("ctx", domain),
        )
        error = sys.modules["homeassistant.exceptions"].HomeAssistantError
        with self.assertRaises(error) as ctx:
            await ent._async_handle_message(user_input, chat_log)
        self.assertIn("maximum tool iterations", str(ctx.exception))
        self.assertEqual(len(calls), self.conv.MAX_TOOL_ITERATIONS)
        self.assertEqual(calls[-1][2], [])

    def test_format_tool_description_optional(self) -> None:
        formatted = self.conv._format_tool(
            types.SimpleNamespace(
                name="light.turn_on",
                description="Turn on a light",
                parameters=object(),
            ),
            None,
        )
        self.assertEqual(formatted["type"], "function")
        self.assertEqual(formatted["function"]["name"], "light.turn_on")
        self.assertEqual(
            formatted["function"]["description"], "Turn on a light"
        )
        self.assertNotIn("oneOf", formatted["function"]["parameters"])
        minimal = self.conv._format_tool(
            types.SimpleNamespace(name="ping", description="", parameters=object()),
            None,
        )
        self.assertNotIn("description", minimal["function"])

    def test_format_tool_voluptuous_fallback(self) -> None:
        calls: list[tuple] = []
        schema = object()

        def convert(parameters, custom_serializer=None):
            calls.append((parameters, custom_serializer))
            return {"type": "object", "oneOf": [{}], "properties": {}}

        orig_probatio = self.conv.probatio
        orig_convert = self.conv._convert_schema
        self.conv.probatio = None
        self.conv._convert_schema = convert
        self.addCleanup(setattr, self.conv, "probatio", orig_probatio)
        self.addCleanup(
            setattr, self.conv, "_convert_schema", orig_convert
        )
        formatted = self.conv._format_tool(
            types.SimpleNamespace(
                name="ping", description="Ping", parameters=schema
            ),
            "serializer",
        )
        self.assertEqual(calls, [(schema, "serializer")])
        self.assertEqual(formatted["function"]["name"], "ping")
        self.assertNotIn("oneOf", formatted["function"]["parameters"])

    async def test_user_attachments_filter_non_image_and_blank_content(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            img_path = pathlib.Path(tmp) / "img.png"
            img_path.write_bytes(b"\x89PNGdata")
            pdf_path = pathlib.Path(tmp) / "doc.pdf"
            pdf_path.write_bytes(b"%PDF")
            image = types.SimpleNamespace(mime_type="image/png", path=img_path)
            document = types.SimpleNamespace(
                mime_type="application/pdf", path=pdf_path
            )
            chat_log = types.SimpleNamespace(
                content=[
                    self.content_types.UserContent(
                        content="", attachments=[image, document]
                    ),
                    self.content_types.UserContent(
                        content="", attachments=[document]
                    ),
                ]
            )
            messages = await self.conv._messages_from_chat_log(chat_log)
        parts = messages[0]["content"]
        self.assertEqual(len(parts), 1)
        self.assertIn("image_url", parts[0])
        self.assertEqual(messages[1], {"role": "user", "content": ""})

    async def test_agent_registration_add_remove(self) -> None:
        recorded: list[tuple] = []
        conv_mod = self.conv.conversation
        orig_set = conv_mod.async_set_agent
        orig_unset = conv_mod.async_unset_agent
        conv_mod.async_set_agent = (
            lambda hass, entry, agent: recorded.append(("set", hass, entry, agent))
        )
        conv_mod.async_unset_agent = (
            lambda hass, entry: recorded.append(("unset", hass, entry))
        )
        self.addCleanup(setattr, conv_mod, "async_set_agent", orig_set)
        self.addCleanup(setattr, conv_mod, "async_unset_agent", orig_unset)
        ent = self._make_entity(object())
        ent.hass = types.SimpleNamespace()
        await ent.async_added_to_hass()
        self.assertEqual(
            recorded, [("set", ent.hass, ent._config_entry, ent)]
        )
        await ent.async_will_remove_from_hass()
        self.assertEqual(recorded[1], ("unset", ent.hass, ent._config_entry))

    def test_supported_languages(self) -> None:
        ent = self._make_entity(object())
        self.assertEqual(ent.supported_languages, "*")


class ChatCompletionTests(unittest.IsolatedAsyncioTestCase):
    """Streaming request shape, tool assembly and error mapping."""

    def setUp(self) -> None:
        self.post_calls: list[tuple] = []
        self.mode = "ok"
        self.content_type = "text/event-stream"
        self.lines: list[bytes] = []
        test_case = self

        class FakeContent:
            def __aiter__(self):
                return self

            async def __anext__(self):
                if test_case.mode == "line_too_long":
                    raise sys.modules["aiohttp.http_exceptions"].LineTooLong(
                        "too long"
                    )
                if test_case.lines:
                    return test_case.lines.pop(0)
                raise StopAsyncIteration

        class FakeResp:
            def __init__(self) -> None:
                self.content = FakeContent()
                self.status = {"401": 401, "500": 500, "302": 302}.get(
                    test_case.mode, 200
                )
                self.content_type = test_case.content_type
                self.request_info = None
                self.history = ()

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            def raise_for_status(self) -> None:
                if test_case.mode in ("401", "500"):
                    raise sys.modules["aiohttp"].ClientResponseError(
                        status=self.status
                    )

        class FakeSession:
            def post(self_, url, **kwargs):
                test_case.post_calls.append((url, kwargs))
                return FakeResp()

        self._orig = coord_module.async_get_clientsession
        coord_module.async_get_clientsession = lambda hass: FakeSession()
        self.addCleanup(
            setattr, coord_module, "async_get_clientsession", self._orig
        )

    def _make_coord(self):
        coord = coord_module.OMLXDataUpdateCoordinator.__new__(
            coord_module.OMLXDataUpdateCoordinator
        )
        coord.hass = object()
        coord.host = "h"
        coord.port = 8443
        coord.api_key = "k"
        coord.use_https = True
        coord.verify_ssl = False
        return coord

    async def test_stream_text_and_tool_assembly(self) -> None:
        self.lines = [
            b'data: {"choices":[{"delta":{"role":"assistant","content":"Hel"},"finish_reason":null}]}\n',
            b'data: {"choices":[{"delta":{"content":"lo"},"finish_reason":null}]}\n',
            b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"call-1","function":{"name":"light.turn_on","arguments":"{\\"entity_id\\":"}}]},"finish_reason":null}]}\n',
            b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"arguments":" \\"light.kitchen\\"}"}}]},"finish_reason":"tool_calls"}]}\n',
            b"data: [DONE]\n",
        ]
        coord = self._make_coord()
        deltas = [
            delta
            async for delta in coord.async_chat_stream(
                "m1", [{"role": "user", "content": "hi"}], [{"type": "function"}]
            )
        ]
        url, kwargs = self.post_calls[-1]
        self.assertTrue(url.startswith("https://h:8443/v1/chat/completions"))
        self.assertIs(kwargs["ssl"], False)
        self.assertIs(kwargs["allow_redirects"], False)
        self.assertEqual(kwargs["timeout"].total, 120)
        self.assertEqual(kwargs["json"]["model"], "m1")
        self.assertTrue(kwargs["json"]["stream"])
        self.assertIn("tools", kwargs["json"])
        self.assertEqual(deltas[0], {"role": "assistant"})
        contents = [d.get("content") for d in deltas if d.get("content")]
        self.assertEqual(contents, ["Hel", "lo"])
        tool_calls = [tc for d in deltas for tc in d.get("tool_calls") or []]
        self.assertEqual(len(tool_calls), 1)
        self.assertEqual(tool_calls[0].id, "call-1")
        self.assertEqual(tool_calls[0].tool_name, "light.turn_on")
        self.assertEqual(tool_calls[0].tool_args, {"entity_id": "light.kitchen"})

    async def test_stream_ignores_non_string_content(self) -> None:
        self.lines = [
            b'data: {"choices":[{"delta":{"content":[{"type":"text","text":"hi"}]},"finish_reason":null}]}\n',
            b'data: {"choices":[{"delta":{"content":"real"},"finish_reason":"stop"}]}\n',
            b"data: [DONE]\n",
        ]
        coord = self._make_coord()
        deltas = [
            delta
            async for delta in coord.async_chat_stream("m1", [], [])
        ]
        self.assertEqual(
            deltas, [{"role": "assistant"}, {"content": "real"}]
        )

    async def test_stream_ignores_malformed_chunks(self) -> None:
        self.lines = [
            b"data: not json\n",
            b": keepalive\n",
            b"data: \n",
            b'data: {"choices":"nope"}\n',
            b'data: {"choices":["nope"]}\n',
            b'data: {"choices":[{"delta":"nope"}]}\n',
            b'data: {"choices":[{"delta":{"tool_calls":5},"finish_reason":null}]}\n',
            b'data: {"choices":[{"delta":{"tool_calls":[{"index":true,"id":"c9","function":{"name":42,"arguments":123}}]},"finish_reason":null}]}\n',
            b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":"nope"}]},"finish_reason":null}]}\n',
            b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"name":"edge","arguments":"{}"}}]},"finish_reason":"tool_calls"}]}\n',
            b'data: {"choices":[{"delta":{"tool_calls":["nope", {"index":"x","id":"c1","function":{"name":"t","arguments":"{}"}}]},"finish_reason":"tool_calls"}]}\n',
            b'data: {"choices":[{"delta":{"content":"ok"},"finish_reason":"stop"}]}\n',
            b"data: [DONE]\n",
        ]
        coord = self._make_coord()
        deltas = [
            delta
            async for delta in coord.async_chat_stream("m1", [], [])
        ]
        tool_calls = [tc for d in deltas for tc in d.get("tool_calls") or []]
        self.assertEqual([tc.tool_name for tc in tool_calls], ["edge", "t"])
        self.assertEqual([tc.id for tc in tool_calls], ["c9", "c1"])
        contents = [d.get("content") for d in deltas if d.get("content")]
        self.assertEqual(contents, ["ok"])

    async def test_stream_reasoning_content_passthrough(self) -> None:
        self.lines = [
            b'data: {"choices":[{"delta":{"reasoning_content":" thinking"},"finish_reason":null}]}\n',
            b'data: {"choices":[{"delta":{"content":"Hi"},"finish_reason":"stop"}]}\n',
            b"data: [DONE]\n",
        ]
        coord = self._make_coord()
        deltas = [
            delta
            async for delta in coord.async_chat_stream("m1", [], [])
        ]
        self.assertEqual(
            deltas,
            [
                {"role": "assistant"},
                {"thinking_content": " thinking"},
                {"content": "Hi"},
            ],
        )

    async def test_stream_auth_error(self) -> None:
        coord = self._make_coord()
        self.mode = "401"
        error = sys.modules["homeassistant.exceptions"].HomeAssistantError
        with self.assertRaises(error) as ctx:
            async for _ in coord.async_chat_stream("m1", [], []):
                pass
        self.assertIn("Authentication failed", str(ctx.exception))

    async def test_stream_line_too_long_error(self) -> None:
        coord = self._make_coord()
        self.mode = "line_too_long"
        error = sys.modules["homeassistant.exceptions"].HomeAssistantError
        with self.assertRaises(error) as ctx:
            async for _ in coord.async_chat_stream("m1", [], []):
                pass
        self.assertIn("line too long", str(ctx.exception))

    async def test_stream_http_500_error(self) -> None:
        coord = self._make_coord()
        self.mode = "500"
        error = sys.modules["homeassistant.exceptions"].HomeAssistantError
        with self.assertRaises(error) as ctx:
            async for _ in coord.async_chat_stream("m1", [], []):
                pass
        self.assertIn("oMLX chat failed (HTTP 500)", str(ctx.exception))

    async def test_stream_redirect_error(self) -> None:
        coord = self._make_coord()
        self.mode = "302"
        error = sys.modules["homeassistant.exceptions"].HomeAssistantError
        with self.assertRaises(error) as ctx:
            async for _ in coord.async_chat_stream("m1", [], []):
                pass
        self.assertIn("oMLX chat failed (HTTP 302)", str(ctx.exception))

    async def test_stream_unexpected_content_type_error(self) -> None:
        coord = self._make_coord()
        self.content_type = "text/html"
        error = sys.modules["homeassistant.exceptions"].HomeAssistantError
        with self.assertRaises(error) as ctx:
            async for _ in coord.async_chat_stream("m1", [], []):
                pass
        self.assertIn("Unexpected response", str(ctx.exception))

    async def test_stream_parallel_tool_calls_and_end_flush(self) -> None:
        self.lines = [
            b'data: {"choices":[{"delta":{"tool_calls":[{"index":1,"id":"c2","function":{"name":"second","arguments":"{\\"b\\":"}}]},"finish_reason":null}]}\n',
            b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c1","function":{"name":"first","arguments":"{\\"a\\":1}"}}]},"finish_reason":null}]}\n',
            b'data: {"choices":[{"delta":{"tool_calls":[{"index":1,"function":{"arguments":"2}"}}]},"finish_reason":null}]}\n',
            b"data: [DONE]\n",
        ]
        coord = self._make_coord()
        deltas = [
            delta
            async for delta in coord.async_chat_stream("m1", [], [])
        ]
        self.assertNotIn("tools", self.post_calls[-1][1]["json"])
        tool_calls = [tc for d in deltas for tc in d.get("tool_calls") or []]
        self.assertEqual([tc.id for tc in tool_calls], ["c1", "c2"])
        self.assertEqual(
            [tc.tool_name for tc in tool_calls], ["first", "second"]
        )
        self.assertEqual(
            [tc.tool_args for tc in tool_calls], [{"a": 1}, {"b": 2}]
        )

    async def test_stream_duplicate_tool_ids_and_blank_args(self) -> None:
        self.lines = [
            b'data: {"choices":[{"delta":{"tool_calls":[{"id":"dup","function":{"name":"a","arguments":"   "}},{"id":"dup","function":{"name":"b","arguments":"{}"}}]},"finish_reason":"tool_calls"}]}\n',
            b"data: [DONE]\n",
        ]
        coord = self._make_coord()
        deltas = [
            delta
            async for delta in coord.async_chat_stream("m1", [], [])
        ]
        tool_calls = [tc for d in deltas for tc in d.get("tool_calls") or []]
        self.assertEqual([tc.id for tc in tool_calls], ["dup", "generated-id"])
        self.assertEqual(
            [tc.tool_name for tc in tool_calls], ["a", "b"]
        )
        self.assertEqual(tool_calls[0].tool_args, {})

    async def test_stream_error_payload_raises(self) -> None:
        self.lines = [b'data: {"error":{"message":"server exploded"}}\n']
        coord = self._make_coord()
        error = sys.modules["homeassistant.exceptions"].HomeAssistantError
        with self.assertRaises(error) as ctx:
            async for _ in coord.async_chat_stream("m1", [], []):
                pass
        self.assertIn("server exploded", str(ctx.exception))

    async def test_timeout_error_message(self) -> None:
        message = coord_module._request_error_message(
            TimeoutError(), "oMLX chat failed"
        )
        self.assertIn("did not respond", message)

    async def test_stream_invalid_tool_arguments(self) -> None:
        self.lines = [
            b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c1","function":{"name":"t","arguments":"not json"}}]},"finish_reason":"tool_calls"}]}\n',
            b"data: [DONE]\n",
        ]
        coord = self._make_coord()
        error = sys.modules["homeassistant.exceptions"].HomeAssistantError
        with self.assertRaises(error) as ctx:
            async for _ in coord.async_chat_stream("m1", [], []):
                pass
        self.assertIn("invalid tool call", str(ctx.exception))

    async def test_stream_tool_arguments_must_be_object(self) -> None:
        self.lines = [
            b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c1","function":{"name":"t","arguments":"[]"}}]},"finish_reason":"tool_calls"}]}\n',
            b"data: [DONE]\n",
        ]
        coord = self._make_coord()
        error = sys.modules["homeassistant.exceptions"].HomeAssistantError
        with self.assertRaises(error) as ctx:
            async for _ in coord.async_chat_stream("m1", [], []):
                pass
        self.assertIn("invalid tool call", str(ctx.exception))

    async def test_stream_empty_tool_name_invalid(self) -> None:
        self.lines = [
            b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c1","function":{"arguments":"{}"}}]},"finish_reason":"tool_calls"}]}\n',
            b"data: [DONE]\n",
        ]
        coord = self._make_coord()
        error = sys.modules["homeassistant.exceptions"].HomeAssistantError
        with self.assertRaises(error) as ctx:
            async for _ in coord.async_chat_stream("m1", [], []):
                pass
        self.assertIn("invalid tool call", str(ctx.exception))

    def test_conversation_model_preference(self) -> None:
        coord = coord_module.OMLXDataUpdateCoordinator.__new__(
            coord_module.OMLXDataUpdateCoordinator
        )
        coord.chat_model = ""
        coord.data = {"active_models": {"models": [{"id": "loaded-1"}]}}
        coord._model_ids = ["disc-1"]
        self.assertEqual(coord.conversation_model(), "loaded-1")
        coord.data = {"active_models": {"models": []}}
        self.assertEqual(coord.conversation_model(), "disc-1")
        coord._model_ids = []
        self.assertIsNone(coord.conversation_model())
        coord.chat_model = "configured-1"
        self.assertEqual(coord.conversation_model(), "configured-1")


class FetchJsonTests(unittest.IsolatedAsyncioTestCase):
    """Real async_fetch_json/async_fetch_stats request construction."""

    def setUp(self) -> None:
        self.get_calls: list[tuple] = []
        self.payload = {"ok": True}
        self.mode = "ok"
        test_case = self

        class FakeResp:
            request_info = None
            history = ()

            def __init__(self) -> None:
                self.status = {"401": 401, "302": 302}.get(test_case.mode, 200)

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            def raise_for_status(self) -> None:
                if test_case.mode == "401":
                    raise sys.modules["aiohttp"].ClientResponseError(
                        status=self.status
                    )

            async def json(self, content_type=None):
                return test_case.payload

        class FakeSession:
            def get(self_, url, **kwargs):
                test_case.get_calls.append((url, kwargs))
                return FakeResp()

        self._orig = coord_module.async_get_clientsession
        coord_module.async_get_clientsession = lambda hass: FakeSession()
        self.addCleanup(
            setattr, coord_module, "async_get_clientsession", self._orig
        )

    async def test_https_url_headers_and_ssl_opt_out(self) -> None:
        conn = coord_module._Connection("h", 8443, "secret", True, False, "")
        data = await coord_module.async_fetch_json(
            object(), conn, "/admin/api/models"
        )
        self.assertEqual(data, {"ok": True})
        url, kwargs = self.get_calls[-1]
        self.assertEqual(url, "https://h:8443/admin/api/models")
        self.assertEqual(kwargs["headers"], {"Authorization": "Bearer secret"})
        self.assertIs(kwargs["ssl"], False)
        self.assertIs(kwargs["allow_redirects"], False)
        self.assertEqual(kwargs["timeout"].total, coord_module.REQUEST_TIMEOUT)

    async def test_stats_ipv6_no_auth_no_ssl_kwarg(self) -> None:
        conn = coord_module._Connection("::1", 8000, "", False, True, "")
        await coord_module.async_fetch_stats(object(), conn)
        url, kwargs = self.get_calls[-1]
        self.assertEqual(url, "http://[::1]:8000/admin/api/stats?scope=session")
        self.assertEqual(kwargs["headers"], {})
        self.assertNotIn("ssl", kwargs)

    async def test_ssl_kwarg_matrix(self) -> None:
        # Remaining (use_https, verify_ssl) combos: verification must stay
        # at the aiohttp default (no ssl kwarg) in both cases.
        for use_https, verify_ssl in [(True, True), (False, False)]:
            with self.subTest(use_https=use_https, verify_ssl=verify_ssl):
                conn = coord_module._Connection(
                    "h", 8000, "", use_https, verify_ssl, ""
                )
                await coord_module.async_fetch_json(object(), conn, "/x")
                url, kwargs = self.get_calls[-1]
                self.assertNotIn("ssl", kwargs)
                scheme = "https" if use_https else "http"
                self.assertTrue(url.startswith(f"{scheme}://"))

    async def test_non_dict_payload_raises_type_error(self) -> None:
        self.payload = [1, 2]
        conn = coord_module._Connection("h", 8000, "", False, True, "")
        with self.assertRaises(TypeError):
            await coord_module.async_fetch_json(object(), conn, "/x")

    async def test_http_error_propagates(self) -> None:
        self.mode = "401"
        conn = coord_module._Connection("h", 8000, "k", False, True, "")
        with self.assertRaises(sys.modules["aiohttp"].ClientResponseError) as ctx:
            await coord_module.async_fetch_json(object(), conn, "/x")
        self.assertEqual(ctx.exception.status, 401)

    async def test_redirect_error_propagates(self) -> None:
        self.mode = "302"
        conn = coord_module._Connection("h", 8000, "k", False, True, "")
        with self.assertRaises(sys.modules["aiohttp"].ClientResponseError) as ctx:
            await coord_module.async_fetch_json(object(), conn, "/x")
        self.assertEqual(ctx.exception.status, 302)


class SelectEntityTests(unittest.IsolatedAsyncioTestCase):
    """Chat model dropdown options, selection and dedup."""

    @classmethod
    def setUpClass(cls) -> None:
        from custom_components.omlx import select as select_module

        cls.select_module = select_module

    def _make(self, chat_model="", options=None, data=None, model_ids=None):
        coord = coord_module.OMLXDataUpdateCoordinator.__new__(
            coord_module.OMLXDataUpdateCoordinator
        )
        coord.chat_model = chat_model
        coord.data = data or {}
        coord._model_ids = model_ids or []
        coord.device_info = {}
        coord.last_update_success = True
        entry = types.SimpleNamespace(entry_id="e1", options=options or {})
        ent = self.select_module.OMLXChatModelSelect(coord, entry)
        self.writes: list[int] = []
        ent.async_write_ha_state = lambda: self.writes.append(1)
        self.updates: list[tuple] = []
        ent.hass = types.SimpleNamespace(
            config_entries=types.SimpleNamespace(
                async_update_entry=lambda e, options=None: self.updates.append(
                    (e, options)
                )
            )
        )
        return ent, coord

    def test_options_auto_loaded_then_discovered(self) -> None:
        ent, _ = self._make(
            data={"active_models": {"models": [{"id": "loaded-1"}]}},
            model_ids=["disc-1", "loaded-1"],
        )
        self.assertEqual(ent.options, ["auto", "loaded-1", "disc-1"])
        self.assertEqual(ent.current_option, "auto")

    def test_options_include_configured_model(self) -> None:
        ent, _ = self._make(chat_model="ghost-model")
        self.assertEqual(ent.options, ["auto", "ghost-model"])
        self.assertEqual(ent.current_option, "ghost-model")

    def test_current_option_configured(self) -> None:
        ent, _ = self._make(chat_model="m1")
        self.assertEqual(ent.current_option, "m1")

    async def test_select_option_persists_and_applies(self) -> None:
        ent, coord = self._make("m1", options={"update_interval": 30})
        await ent.async_select_option("m2")
        self.assertEqual(coord.chat_model, "m2")
        self.assertEqual(
            self.updates[0][1], {"update_interval": 30, "chat_model": "m2"}
        )
        await ent.async_select_option("auto")
        self.assertEqual(coord.chat_model, "")
        self.assertEqual(ent.current_option, "auto")
        self.assertEqual(len(self.writes), 2)
        ent._handle_coordinator_update()
        self.assertEqual(len(self.writes), 2)

    def test_dedup_skips_unchanged_writes(self) -> None:
        ent, coord = self._make(
            "m1", data={"active_models": {"models": []}}
        )
        ent._handle_coordinator_update()
        ent._handle_coordinator_update()
        self.assertEqual(len(self.writes), 1)
        coord.chat_model = "m2"
        ent._handle_coordinator_update()
        self.assertEqual(len(self.writes), 2)

class PlatformSetupTests(unittest.IsolatedAsyncioTestCase):
    """Platform setup wiring, entity metadata and description invariants."""

    async def _setup(self, module):
        coord = coord_module.OMLXDataUpdateCoordinator.__new__(
            coord_module.OMLXDataUpdateCoordinator
        )
        coord.device_info = {"identifiers": {("omlx", "e1")}}
        coord.data = {}
        coord.last_update_success = True
        coord.chat_model = ""
        coord._model_ids = []
        hass = types.SimpleNamespace(data={"omlx": {"e1": coord}})
        entry = types.SimpleNamespace(entry_id="e1", options={}, data={})
        added: list = []

        def async_add_entities(entities) -> None:
            added.extend(entities)

        await module.async_setup_entry(hass, entry, async_add_entities)
        return coord, added

    async def test_platform_setup_counts_and_metadata(self) -> None:
        from custom_components.omlx import (
            button,
            conversation,
            number,
            select,
            sensor,
        )

        cases = (
            (sensor, 51, "sensor"),
            (number, 2, "number"),
            (button, 5, "button"),
            (select, 1, "select"),
            (conversation, 1, "conversation"),
        )
        for module, count, label in cases:
            with self.subTest(platform=label):
                coord, added = await self._setup(module)
                self.assertEqual(len(added), count)
                unique_ids = [ent._attr_unique_id for ent in added]
                self.assertEqual(len(set(unique_ids)), count)
                for ent in added:
                    self.assertTrue(ent._attr_unique_id.startswith("e1_"))
                    self.assertEqual(ent._attr_device_info, coord.device_info)
                    self.assertTrue(ent._attr_has_entity_name)

    def test_description_invariants(self) -> None:
        from custom_components.omlx import button, number, select, sensor

        all_sensors = (*sensor.SENSORS, *sensor.ALLTIME_SENSORS)
        self.assertEqual(len(sensor.SENSORS), 43)
        self.assertEqual(len(sensor.ALLTIME_SENSORS), 8)
        self.assertEqual(len(all_sensors), 51)
        self.assertEqual(len({d.key for d in all_sensors}), 51)
        self.assertEqual(
            {d.key for d in sensor.ALLTIME_SENSORS},
            {f"alltime_{key}" for key in sensor._ALLTIME_KEYS},
        )
        self.assertEqual(
            {
                d.key
                for d in sensor.SENSORS
                if d.native_unit_of_measurement == "M tokens"
            },
            set(sensor._TOKEN_KEYS),
        )
        for desc in (
            *all_sensors,
            *button.BUTTONS,
            *number.NUMBERS,
            select.CHAT_MODEL,
        ):
            with self.subTest(key=desc.key):
                self.assertTrue(desc.icon)
        self.assertEqual(len({d.key for d in button.BUTTONS}), 5)
        self.assertEqual(len({d.path for d in button.BUTTONS}), 5)
        self.assertTrue(
            all("restart" not in d.path for d in button.BUTTONS)
        )
        self.assertEqual(len({d.key for d in number.NUMBERS}), 2)


class RepositoryInvariantTests(unittest.TestCase):
    """Manifest key order and translation drift invariants."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.root = (
            pathlib.Path(__file__).resolve().parent.parent
            / "custom_components"
            / "omlx"
        )

    def _flatten(self, data: dict, prefix: str = "") -> set[str]:
        keys: set[str] = set()
        for key, value in data.items():
            full = f"{prefix}.{key}" if prefix else key
            if isinstance(value, dict):
                keys |= self._flatten(value, full)
            else:
                keys.add(full)
        return keys

    def test_strings_match_english_translation(self) -> None:
        strings = json.loads(
            (self.root / "strings.json").read_text(encoding="utf-8")
        )
        english = json.loads(
            (self.root / "translations" / "en.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(strings, english)

    def test_all_locales_mirror_string_keys(self) -> None:
        strings = json.loads(
            (self.root / "strings.json").read_text(encoding="utf-8")
        )
        base_keys = self._flatten(strings)
        translation_files = sorted(
            (self.root / "translations").glob("*.json")
        )
        self.assertGreaterEqual(len(translation_files), 7)
        for path in translation_files:
            with self.subTest(locale=path.name):
                other = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(self._flatten(other), base_keys)

    def test_manifest_key_order_and_version(self) -> None:
        manifest = json.loads(
            (self.root / "manifest.json").read_text(encoding="utf-8")
        )
        keys = list(manifest)
        self.assertEqual(keys[:2], ["domain", "name"])
        self.assertEqual(keys[2:], sorted(keys[2:]))
        self.assertRegex(manifest["version"], r"^\d+\.\d+\.\d+$")


class IntegrationInitTests(unittest.IsolatedAsyncioTestCase):
    """Setup/unload entry lifecycle and hass.data cleanup."""

    @classmethod
    def setUpClass(cls) -> None:
        root = pathlib.Path(__file__).resolve().parent.parent
        spec = importlib.util.spec_from_file_location(
            "custom_components.omlx._integration_init",
            root / "custom_components" / "omlx" / "__init__.py",
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        cls.addClassCleanup(sys.modules.pop, spec.name, None)
        assert spec.loader is not None
        spec.loader.exec_module(module)
        cls.init = module

    def _fake_hass(self, unload_result=True):
        self.forwarded: list[tuple] = []
        self.unloaded: list[tuple] = []

        async def forward(entry, platforms):
            self.forwarded.append((entry, platforms))

        async def unload(entry, platforms):
            self.unloaded.append((entry, platforms))
            return unload_result

        return types.SimpleNamespace(
            data={},
            config_entries=types.SimpleNamespace(
                async_forward_entry_setups=forward,
                async_unload_platforms=unload,
            ),
        )

    async def test_setup_stores_coordinator_and_forwards_platforms(self) -> None:
        created: list[tuple] = []
        refreshed: list[int] = []

        class FakeCoordinator:
            def __init__(self, hass, entry):
                created.append((hass, entry))

            async def async_config_entry_first_refresh(self):
                refreshed.append(1)

        orig = self.init.OMLXDataUpdateCoordinator
        self.init.OMLXDataUpdateCoordinator = FakeCoordinator
        self.addCleanup(
            setattr, self.init, "OMLXDataUpdateCoordinator", orig
        )
        hass = self._fake_hass()
        entry = types.SimpleNamespace(entry_id="e1")
        self.assertTrue(await self.init.async_setup_entry(hass, entry))
        self.assertEqual(created, [(hass, entry)])
        self.assertEqual(refreshed, [1])
        self.assertIsInstance(hass.data["omlx"]["e1"], FakeCoordinator)
        self.assertEqual(self.forwarded, [(entry, self.init.PLATFORMS)])
        self.assertEqual(
            set(self.init.PLATFORMS),
            {"sensor", "number", "button", "conversation", "select"},
        )

    async def test_setup_forward_failure_cleans_up_coordinator(self) -> None:
        shutdown: list[int] = []

        class FakeCoordinator:
            def __init__(self, hass, entry):
                pass

            async def async_config_entry_first_refresh(self):
                pass

            async def async_shutdown(self):
                shutdown.append(1)

        orig = self.init.OMLXDataUpdateCoordinator
        self.init.OMLXDataUpdateCoordinator = FakeCoordinator
        self.addCleanup(
            setattr, self.init, "OMLXDataUpdateCoordinator", orig
        )
        hass = self._fake_hass()

        async def fail_forward(entry, platforms):
            raise RuntimeError("platform failed")

        hass.config_entries.async_forward_entry_setups = fail_forward
        entry = types.SimpleNamespace(entry_id="e1")
        with self.assertRaises(RuntimeError):
            await self.init.async_setup_entry(hass, entry)
        self.assertEqual(hass.data, {})
        self.assertEqual(shutdown, [1])
        self.assertEqual(self.unloaded, [(entry, self.init.PLATFORMS)])

    async def test_unload_last_entry_clears_domain_data(self) -> None:
        hass = self._fake_hass(unload_result=True)
        hass.data = {"omlx": {"e1": object()}}
        entry = types.SimpleNamespace(entry_id="e1")
        self.assertTrue(await self.init.async_unload_entry(hass, entry))
        self.assertEqual(hass.data, {})
        self.assertEqual(self.unloaded, [(entry, self.init.PLATFORMS)])

    async def test_unload_other_entry_remaining_keeps_domain_data(self) -> None:
        hass = self._fake_hass(unload_result=True)
        remaining = object()
        hass.data = {"omlx": {"e1": object(), "e2": remaining}}
        entry = types.SimpleNamespace(entry_id="e1")
        self.assertTrue(await self.init.async_unload_entry(hass, entry))
        self.assertEqual(hass.data, {"omlx": {"e2": remaining}})

    async def test_unload_failure_keeps_data(self) -> None:
        hass = self._fake_hass(unload_result=False)
        coord = object()
        hass.data = {"omlx": {"e1": coord}}
        entry = types.SimpleNamespace(entry_id="e1")
        self.assertFalse(await self.init.async_unload_entry(hass, entry))
        self.assertEqual(hass.data, {"omlx": {"e1": coord}})


if __name__ == "__main__":
    unittest.main()
