"""API client and data coordinator for oMLX."""

from __future__ import annotations

import logging
import math
import time
from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    ALLTIME_REFRESH_INTERVAL,
    CONF_API_KEY,
    CONF_HOST,
    CONF_PORT,
    CONF_UPDATE_INTERVAL,
    CONF_USE_HTTPS,
    CONF_VERIFY_SSL,
    DEFAULT_UPDATE_INTERVAL,
    DEVICE_INFO_PATH,
    DOMAIN,
    MAX_UPDATE_INTERVAL,
    MIN_UPDATE_INTERVAL,
    MODELS_PATH,
    REQUEST_TIMEOUT,
    STATS_PATH,
    UNREACHABLE_MAX_PROBE_INTERVAL,
    UNREACHABLE_PROBE_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)


def parse_host_port(value: str) -> tuple[str, int | None]:
    """Split a pasted host, host:port, or URL into (host, port or None)."""
    value = str(value).strip()
    if "://" in value:
        try:
            parsed = urlsplit(value)
            hostname = parsed.hostname or ""
        except ValueError:
            return "", None
        try:
            return hostname, parsed.port
        except ValueError:
            return hostname, None

    value = value.split("/", 1)[0]
    if value.startswith("[") and "]" in value:
        host, _, rest = value[1:].partition("]")
        port = rest[1:] if rest.startswith(":") else ""
        return host, int(port) if port.isdigit() else None
    if value.count(":") == 1:
        host, _, port = value.partition(":")
        if port.isdigit() and host:
            return host, int(port)
    return value, None


def base_url(host: str, port: int, use_https: bool = False) -> str:
    """Return the server base URL, bracketing IPv6 hosts."""
    netloc = f"[{host}]" if ":" in host and not host.startswith("[") else host
    scheme = "https" if use_https else "http"
    return f"{scheme}://{netloc}:{port}"


async def async_fetch_json(
    hass: HomeAssistant,
    host: str,
    port: int,
    api_key: str,
    path: str,
    use_https: bool = False,
    verify_ssl: bool = True,
) -> dict[str, Any]:
    """GET a JSON object from an oMLX admin endpoint."""
    url = f"{base_url(host, port, use_https)}{path}"
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    session = async_get_clientsession(hass)
    ssl_kwargs = {"ssl": False} if use_https and not verify_ssl else {}

    async with session.get(
        url,
        headers=headers,
        timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
        **ssl_kwargs,
    ) as response:
        response.raise_for_status()
        data = await response.json(content_type=None)

    if not isinstance(data, dict):
        raise TypeError("Unexpected response from oMLX")
    return data


async def async_fetch_stats(
    hass: HomeAssistant,
    host: str,
    port: int,
    api_key: str = "",
    scope: str = "session",
    use_https: bool = False,
    verify_ssl: bool = True,
) -> dict[str, Any]:
    """Fetch one stats payload from an oMLX server."""
    return await async_fetch_json(
        hass,
        host,
        port,
        api_key,
        f"{STATS_PATH}?scope={scope}",
        use_https=use_https,
        verify_ssl=verify_ssl,
    )


def value_at(data: dict[str, Any], path: str) -> Any:
    """Read a dotted path from nested stats JSON."""
    value: Any = data
    for key in path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def human_bytes(value: Any) -> Any:
    """Format a byte count with the largest fitting binary unit."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return value
    size = float(value)
    if not math.isfinite(size):
        return value
    sign = "-" if size < 0 else ""
    size = abs(size)
    unit = "B"
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if size < 1024:
            break
        size /= 1024
    else:
        unit = "PiB"
    return f"{sign}{size:.0f} {unit}" if unit == "B" else f"{sign}{size:.2f} {unit}"


def human_count(value: Any) -> Any:
    """Abbreviate a large count with K, M or G."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return value
    for unit, size in (("G", 1_000_000_000), ("M", 1_000_000), ("K", 1_000)):
        if abs(value) >= size:
            return f"{value / size:.2f} {unit}"
    return f"{value:.0f}"


def normalize_interval(value: Any) -> int:
    """Clamp a stored or entered interval to the supported range."""
    try:
        seconds = int(value)
    except (TypeError, ValueError, OverflowError):
        return DEFAULT_UPDATE_INTERVAL
    return min(MAX_UPDATE_INTERVAL, max(MIN_UPDATE_INTERVAL, seconds))


class OMLXDataUpdateCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Poll oMLX stats and keep entities in sync."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        # Normalize at startup so entries stored by older versions with a
        # pasted "host:port" or bracketed IPv6 host still connect.
        self.host: str = parse_host_port(entry.data[CONF_HOST])[0]
        self.port: int = entry.data[CONF_PORT]
        self.api_key: str = entry.data.get(CONF_API_KEY, "")
        self.use_https: bool = bool(entry.data.get(CONF_USE_HTTPS, False))
        self.verify_ssl: bool = bool(entry.data.get(CONF_VERIFY_SSL, True))
        self._alltime_data: dict[str, Any] | None = None
        self._alltime_fetched_at = 0.0
        self._device_info_data: dict[str, Any] | None = None
        self._device_info_fetched_at = 0.0
        self._models_total: int | None = None
        self._models_fetched_at = 0.0
        interval = normalize_interval(
            entry.options.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL)
        )
        self._base_interval = interval
        self._consecutive_failures = 0

        self.device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="oMLX",
            model="oMLX server",
            configuration_url=f"{base_url(self.host, self.port, self.use_https)}/admin",
        )
        super().__init__(
            hass,
            logger=_LOGGER,
            name=f"{DOMAIN} {self.host}:{self.port}",
            update_interval=timedelta(seconds=interval),
            always_update=False,
        )

    def set_update_interval(self, seconds: int) -> None:
        """Set the base poll interval and clear any failure backoff."""
        self._base_interval = seconds
        self._consecutive_failures = 0
        self.update_interval = timedelta(seconds=seconds)

    async def async_post(self, action_path: str) -> None:
        """POST to an admin action endpoint, raising HomeAssistantError."""
        url = f"{base_url(self.host, self.port, self.use_https)}{action_path}"
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        session = async_get_clientsession(self.hass)
        ssl_kwargs = {"ssl": False} if self.use_https and not self.verify_ssl else {}
        try:
            async with session.post(
                url,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
                **ssl_kwargs,
            ) as response:
                response.raise_for_status()
        except aiohttp.ClientResponseError as err:
            if err.status in (401, 403):
                raise HomeAssistantError(
                    "Authentication failed; check the oMLX API key"
                ) from err
            raise HomeAssistantError(
                f"oMLX action failed (HTTP {err.status})"
            ) from err
        except (aiohttp.ClientError, TimeoutError) as err:
            raise HomeAssistantError("Could not reach the oMLX server") from err

    def _record_failure(self) -> None:
        """Back off the poll interval after a failed fetch.

        Probing a down server starts at least UNREACHABLE_PROBE_INTERVAL
        out (regardless of a short configured refresh) and doubles from
        there, capped at UNREACHABLE_MAX_PROBE_INTERVAL (or the configured
        interval if that is longer, so probing never speeds up).
        """
        self._consecutive_failures += 1
        backoff = min(
            max(
                self._base_interval * 2**self._consecutive_failures,
                UNREACHABLE_PROBE_INTERVAL,
            ),
            max(UNREACHABLE_MAX_PROBE_INTERVAL, self._base_interval),
        )
        self.update_interval = timedelta(seconds=backoff)
        _LOGGER.debug(
            "Fetch failed (%s in a row); next poll in %s s",
            self._consecutive_failures,
            backoff,
        )

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch the latest stats.

        Session stats are fetched on every poll. All-time stats change
        slowly, so they are refreshed at most every
        ALLTIME_REFRESH_INTERVAL seconds to save requests; a transient
        failure then keeps the previous all-time data instead of failing
        the whole update.
        """
        try:
            data = await async_fetch_stats(
                self.hass,
                self.host,
                self.port,
                self.api_key,
                use_https=self.use_https,
                verify_ssl=self.verify_ssl,
            )
        except aiohttp.ClientResponseError as err:
            if err.status in (401, 403):
                raise ConfigEntryAuthFailed(
                    "Authentication failed; check the oMLX API key"
                ) from err
            self._record_failure()
            raise UpdateFailed(f"Error fetching oMLX stats: {err}") from err
        except (aiohttp.ClientError, TimeoutError, TypeError, ValueError) as err:
            self._record_failure()
            raise UpdateFailed(f"Error fetching oMLX stats: {err}") from err

        now = time.monotonic()
        if (
            self._alltime_data is None
            or now - self._alltime_fetched_at >= ALLTIME_REFRESH_INTERVAL
        ):
            try:
                alltime = await async_fetch_stats(
                    self.hass,
                    self.host,
                    self.port,
                    self.api_key,
                    scope="alltime",
                    use_https=self.use_https,
                    verify_ssl=self.verify_ssl,
                )
            except aiohttp.ClientResponseError as err:
                if err.status in (401, 403):
                    raise ConfigEntryAuthFailed(
                        "Authentication failed; check the oMLX API key"
                    ) from err
                if self._alltime_data is None:
                    self._record_failure()
                    raise UpdateFailed(
                        f"Error fetching oMLX stats: {err}"
                    ) from err
                _LOGGER.debug(
                    "All-time stats refresh failed, keeping previous data: %s", err
                )
            except (aiohttp.ClientError, TimeoutError, TypeError, ValueError) as err:
                if self._alltime_data is None:
                    self._record_failure()
                    raise UpdateFailed(
                        f"Error fetching oMLX stats: {err}"
                    ) from err
                _LOGGER.debug(
                    "All-time stats refresh failed, keeping previous data: %s", err
                )
            else:
                self._alltime_data = alltime
            self._alltime_fetched_at = now

        # Device info is static hardware data: fetch once, retry slowly.
        if self._device_info_data is None and (
            now - self._device_info_fetched_at >= ALLTIME_REFRESH_INTERVAL
        ):
            try:
                info = await async_fetch_json(
                    self.hass,
                    self.host,
                    self.port,
                    self.api_key,
                    DEVICE_INFO_PATH,
                    use_https=self.use_https,
                    verify_ssl=self.verify_ssl,
                )
            except (aiohttp.ClientError, TimeoutError, TypeError, ValueError) as err:
                _LOGGER.debug("Device info fetch failed: %s", err)
            else:
                info.pop("owner_hash", None)
                self._device_info_data = info
            self._device_info_fetched_at = now

        # Total discovered-model count changes rarely; same slow cadence.
        if now - self._models_fetched_at >= ALLTIME_REFRESH_INTERVAL:
            try:
                payload = await async_fetch_json(
                    self.hass,
                    self.host,
                    self.port,
                    self.api_key,
                    MODELS_PATH,
                    use_https=self.use_https,
                    verify_ssl=self.verify_ssl,
                )
            except (aiohttp.ClientError, TimeoutError, TypeError, ValueError) as err:
                _LOGGER.debug("Models fetch failed: %s", err)
            else:
                models = payload.get("models")
                if isinstance(models, list):
                    self._models_total = len(models)
            self._models_fetched_at = now

        if self._consecutive_failures:
            self._consecutive_failures = 0
            self.update_interval = timedelta(seconds=self._base_interval)

        data["alltime"] = self._alltime_data
        data["device_info"] = self._device_info_data
        data["models_total"] = self._models_total
        return data
