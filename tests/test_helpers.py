"""Unit tests for the integration's pure helpers.

Home Assistant and aiohttp are replaced with minimal stubs so the helpers
can be tested in a bare Python environment (as in CI) without installing
Home Assistant. Only stub the names coordinator.py touches at import time.
"""

from __future__ import annotations

import pathlib
import sys
import types
import unittest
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
        def __init__(self, status: int = 0) -> None:
            super().__init__(status)
            self.status = status

    class ClientTimeout:
        def __init__(self, total: float | None = None) -> None:
            self.total = total

    aiohttp.ClientError = ClientError
    aiohttp.ClientResponseError = ClientResponseError
    aiohttp.ClientTimeout = ClientTimeout

    config_entries = _stub_module("homeassistant.config_entries")
    config_entries.ConfigEntry = object

    core = _stub_module("homeassistant.core")
    core.HomeAssistant = object

    exceptions = _stub_module("homeassistant.exceptions")

    class ConfigEntryAuthFailed(Exception):
        pass

    class HomeAssistantError(Exception):
        pass

    exceptions.ConfigEntryAuthFailed = ConfigEntryAuthFailed
    exceptions.HomeAssistantError = HomeAssistantError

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
            pass

    class UpdateFailed(Exception):
        pass

    update_coordinator.DataUpdateCoordinator = DataUpdateCoordinator
    update_coordinator.UpdateFailed = UpdateFailed

    # Load custom_components.omlx.coordinator without executing the
    # integration package __init__ (which needs a full HA runtime).
    root = pathlib.Path(__file__).resolve().parent.parent
    pkg = _stub_module("custom_components")
    pkg.__path__ = [str(root / "custom_components")]  # type: ignore[attr-defined]
    sub = _stub_module("custom_components.omlx")
    sub.__path__ = [str(root / "custom_components" / "omlx")]  # type: ignore[attr-defined]


_install_stubs()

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
            "host/": ("host", None),
            "host:8000/path": ("host", 8000),
            "": ("", None),
            "  spaced.local  ": ("spaced.local", None),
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
            ("abc", 15),
            (float("nan"), 15),
            (float("inf"), 15),
            (7.9, 7),
        ]
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(normalize_interval(value), expected)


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


class BaseUrlTests(unittest.TestCase):
    def test_schemes_and_ipv6(self) -> None:
        self.assertEqual(base_url("192.168.1.70", 8000), "http://192.168.1.70:8000")
        self.assertEqual(
            base_url("192.168.1.70", 8443, True), "https://192.168.1.70:8443"
        )
        self.assertEqual(base_url("::1", 8000), "http://[::1]:8000")
        self.assertEqual(base_url("[::1]", 8000, True), "https://[::1]:8000")


if __name__ == "__main__":
    unittest.main()
