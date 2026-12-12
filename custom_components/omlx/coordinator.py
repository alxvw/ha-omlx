"""API client and data coordinator for oMLX."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import time
from collections.abc import AsyncGenerator
from datetime import timedelta
from typing import Any, NoReturn
from urllib.parse import urlsplit

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.llm import ToolInput
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    ACTION_TIMEOUT,
    ALLTIME_REFRESH_INTERVAL,
    CHAT_TIMEOUT,
    CONF_API_KEY,
    CONF_CHAT_MODEL,
    CONF_HOST,
    CONF_LOADED_UPDATE_INTERVAL,
    CONF_PORT,
    CONF_UPDATE_INTERVAL,
    CONF_USE_HTTPS,
    CONF_VERIFY_SSL,
    DEFAULT_LOADED_UPDATE_INTERVAL,
    DEFAULT_UPDATE_INTERVAL,
    DEVICE_INFO_PATH,
    DOMAIN,
    MAX_UPDATE_INTERVAL,
    MIN_UPDATE_INTERVAL,
    MODELS_PATH,
    MODELS_REFRESH_INTERVAL,
    REQUEST_TIMEOUT,
    SETTINGS_PATH,
    STATS_PATH,
    UNREACHABLE_GRACE_INTERVAL,
    UNREACHABLE_MAX_PROBE_INTERVAL,
    UNREACHABLE_PROBE_INTERVAL,
    USAGE_PATH,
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
        return host, _parse_port(port)
    if value.count(":") == 1:
        host, _, port = value.partition(":")
        if port.isdigit() and host:
            return host, _parse_port(port)
    return value, None


def _parse_port(port: str) -> int | None:
    """Return port if it is a usable TCP port (1-65535), else None."""
    if not port.isdigit() or len(port) > 5:
        return None
    value = int(port)
    return value if 1 <= value <= 65535 else None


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
        return None
    sign = "-" if size < 0 else ""
    size = abs(size)
    unit = "B"
    for next_unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        unit = next_unit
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
    if not math.isfinite(value):
        return None
    for unit, size in (("G", 1_000_000_000), ("M", 1_000_000), ("K", 1_000)):
        if abs(value) >= size:
            return f"{value / size:.2f} {unit}"
    return f"{value:.0f}"


def normalize_interval(value: Any) -> int:
    """Clamp a stored or entered interval to the supported range."""
    if isinstance(value, bool):
        return DEFAULT_UPDATE_INTERVAL
    try:
        seconds = int(value)
    except (TypeError, ValueError, OverflowError):
        return DEFAULT_UPDATE_INTERVAL
    return min(MAX_UPDATE_INTERVAL, max(MIN_UPDATE_INTERVAL, seconds))


def _tool_inputs(fragments: dict[int, dict[str, Any]]) -> list[ToolInput]:
    """Assemble complete ToolInput objects from streamed fragments."""
    tool_inputs: list[ToolInput] = []
    for index in sorted(fragments):
        fragment = fragments[index]
        try:
            if not isinstance(fragment["name"], str) or not fragment["name"]:
                raise TypeError("tool call has no name")
            arguments = json.loads(fragment["arguments"] or "{}")
            if not isinstance(arguments, dict):
                raise TypeError("tool arguments are not an object")
            kwargs: dict[str, Any] = {
                "tool_name": fragment["name"],
                "tool_args": arguments,
            }
            if fragment["id"]:
                kwargs["id"] = fragment["id"]
            tool_inputs.append(ToolInput(**kwargs))
        except (TypeError, ValueError) as err:
            raise HomeAssistantError(
                "Model returned an invalid tool call"
            ) from err
    return tool_inputs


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
        # Options (set via the Chat model text entity) win over the
        # reconfigure-time data value; blank in both means automatic.
        self.chat_model: str = str(
            entry.options.get(
                CONF_CHAT_MODEL, entry.data.get(CONF_CHAT_MODEL, "")
            )
            or ""
        ).strip()
        # -inf so the first poll is always due, even on a host that booted
        # moments ago (monotonic() can be < ALLTIME_REFRESH_INTERVAL then).
        self._alltime_data: dict[str, Any] | None = None
        self._alltime_fetched_at = float("-inf")
        self._device_info_data: dict[str, Any] | None = None
        self._device_info_fetched_at = float("-inf")
        self._models_total: int | None = None
        self._model_ids: list[str] = []
        self._models_fetched_at = float("-inf")
        self._usage_today_data: dict[str, Any] | None = None
        self._usage_fetched_at = float("-inf")
        self._settings_data: dict[str, Any] | None = None
        self._settings_fetched_at = float("-inf")
        self._idle_interval = normalize_interval(
            entry.options.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL)
        )
        self._loaded_interval = normalize_interval(
            entry.options.get(
                CONF_LOADED_UPDATE_INTERVAL, DEFAULT_LOADED_UPDATE_INTERVAL
            )
        )
        self._models_loaded = False
        self._consecutive_failures = 0
        self._failure_since: float | None = None
        self._post_grace_failures = 0

        self.device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="oMLX",
            model="oMLX server",
            configuration_url=(
                f"{base_url(self.host, self.port, self.use_https)}/admin"
            ),
        )
        super().__init__(
            hass,
            logger=_LOGGER,
            name=f"{DOMAIN} {self.host}:{self.port}",
            update_interval=timedelta(seconds=self._idle_interval),
            always_update=False,
        )

    def _current_interval(self) -> int:
        """Effective poll interval for the current loaded state."""
        return self._loaded_interval if self._models_loaded else self._idle_interval

    def _reset_failure_state(self) -> None:
        self._consecutive_failures = 0
        self._failure_since = None
        self._post_grace_failures = 0

    def set_update_interval(self, seconds: int) -> None:
        """Set the no-model-loaded poll interval and clear failure backoff."""
        self._idle_interval = seconds
        self._reset_failure_state()
        self.update_interval = timedelta(seconds=self._current_interval())

    def set_loaded_update_interval(self, seconds: int) -> None:
        """Set the model-loaded poll interval and clear failure backoff."""
        self._loaded_interval = seconds
        self._reset_failure_state()
        self.update_interval = timedelta(seconds=self._current_interval())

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
                timeout=aiohttp.ClientTimeout(total=ACTION_TIMEOUT),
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

        # Actions change throttled data (cleared counters, rescanned
        # models); force those endpoints to refetch on the next refresh.
        self._alltime_fetched_at = float("-inf")
        self._models_fetched_at = float("-inf")

    def conversation_model(self) -> str | None:
        """Chat model id: configured model, else first loaded/discovered."""
        if self.chat_model:
            return self.chat_model
        data = self.data or {}
        active = data.get("active_models")
        models = active.get("models") if isinstance(active, dict) else None
        if isinstance(models, list):
            for model in models:
                model_id = model.get("id") if isinstance(model, dict) else None
                if isinstance(model_id, str) and model_id:
                    return model_id
        return self._model_ids[0] if self._model_ids else None

    def chat_model_options(self) -> list[str]:
        """Dropdown options for chat model: auto, loaded models, discovered."""
        options = ["auto"]
        seen = {"auto"}
        data = self.data or {}
        active = data.get("active_models")
        models = active.get("models") if isinstance(active, dict) else None
        if isinstance(models, list):
            for model in models:
                model_id = model.get("id") if isinstance(model, dict) else None
                if isinstance(model_id, str) and model_id and model_id not in seen:
                    seen.add(model_id)
                    options.append(model_id)
        for model_id in self._model_ids:
            if model_id not in seen:
                seen.add(model_id)
                options.append(model_id)
        if self.chat_model and self.chat_model not in seen:
            options.append(self.chat_model)
        return options

    async def async_chat_stream(
        self,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> AsyncGenerator[dict[str, Any], None]:
        """Stream /v1/chat/completions deltas (content and complete tool calls).

        Tool-call fragments are accumulated by index and yielded once each,
        as HA ToolInput objects, when the model finishes its turn.
        """
        url = f"{base_url(self.host, self.port, self.use_https)}/v1/chat/completions"
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": True,
        }
        if tools:
            payload["tools"] = tools
        session = async_get_clientsession(self.hass)
        ssl_kwargs = {"ssl": False} if self.use_https and not self.verify_ssl else {}
        try:
            async with session.post(
                url,
                json=payload,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=CHAT_TIMEOUT),
                **ssl_kwargs,
            ) as response:
                response.raise_for_status()
                fragments: dict[int, dict[str, Any]] = {}
                async for line in response.content:
                    if not line.startswith(b"data:"):
                        continue
                    data_str = line[5:].strip()
                    if not data_str or data_str == b"[DONE]":
                        continue
                    try:
                        chunk = json.loads(data_str)
                    except ValueError:
                        continue
                    choices = chunk.get("choices") if isinstance(chunk, dict) else None
                    if not isinstance(choices, list) or not choices:
                        continue
                    choice = choices[0]
                    if not isinstance(choice, dict):
                        continue
                    delta = choice.get("delta") or {}
                    if not isinstance(delta, dict):
                        continue
                    content_delta = delta.get("content")
                    if isinstance(content_delta, str) and content_delta:
                        yield {"content": content_delta}
                    reasoning_delta = delta.get("reasoning_content")
                    if isinstance(reasoning_delta, str) and reasoning_delta:
                        yield {"thinking_content": reasoning_delta}
                    raw_calls = delta.get("tool_calls")
                    if not isinstance(raw_calls, list):
                        raw_calls = []
                    for raw_call in raw_calls:
                        if not isinstance(raw_call, dict):
                            continue
                        raw_index = raw_call.get("index", 0)
                        index = (
                            raw_index
                            if isinstance(raw_index, int)
                            and not isinstance(raw_index, bool)
                            else 0
                        )
                        fragment = fragments.setdefault(
                            index,
                            {"id": None, "name": "", "arguments": ""},
                        )
                        raw_id = raw_call.get("id")
                        if isinstance(raw_id, str) and raw_id:
                            fragment["id"] = raw_id
                        function = raw_call.get("function")
                        if not isinstance(function, dict):
                            function = {}
                        name_part = function.get("name")
                        if isinstance(name_part, str):
                            fragment["name"] += name_part
                        args_part = function.get("arguments")
                        if isinstance(args_part, str):
                            fragment["arguments"] += args_part
                    if choice.get("finish_reason") == "tool_calls" and fragments:
                        yield {"tool_calls": _tool_inputs(fragments)}
                        fragments.clear()
                if fragments:
                    yield {"tool_calls": _tool_inputs(fragments)}
        except aiohttp.ClientResponseError as err:
            if err.status in (401, 403):
                raise HomeAssistantError(
                    "Authentication failed; check the oMLX API key"
                ) from err
            raise HomeAssistantError(
                f"oMLX chat failed (HTTP {err.status})"
            ) from err
        except (aiohttp.ClientError, TimeoutError) as err:
            raise HomeAssistantError("Could not reach the oMLX server") from err

    def _record_failure(self) -> None:
        """Back off the poll interval after a failed fetch.

        For the first UNREACHABLE_GRACE_INTERVAL seconds of an outage,
        keep probing at max(configured interval,
        UNREACHABLE_PROBE_INTERVAL). After that, double the probe
        interval per failure, capped at UNREACHABLE_MAX_PROBE_INTERVAL
        (or the configured interval if longer, so probing never speeds
        up).
        """
        now = time.monotonic()
        if self._failure_since is None:
            self._failure_since = now
        self._consecutive_failures += 1
        base = self._current_interval()
        grace_probe = max(base, UNREACHABLE_PROBE_INTERVAL)
        if now - self._failure_since < UNREACHABLE_GRACE_INTERVAL:
            backoff = grace_probe
        else:
            self._post_grace_failures += 1
            backoff = min(
                grace_probe * 2**self._post_grace_failures,
                max(UNREACHABLE_MAX_PROBE_INTERVAL, base),
            )
        self.update_interval = timedelta(seconds=backoff)
        _LOGGER.debug(
            "Fetch failed (%s in a row); next poll in %s s",
            self._consecutive_failures,
            backoff,
        )

    def _raise_fetch_error(self, err: BaseException) -> NoReturn:
        """Map a session fetch failure to the proper exception."""
        if isinstance(err, asyncio.CancelledError):
            raise err
        if isinstance(err, aiohttp.ClientResponseError) and err.status in (401, 403):
            raise ConfigEntryAuthFailed(
                "Authentication failed; check the oMLX API key"
            ) from err
        self._record_failure()
        raise UpdateFailed(f"Error fetching oMLX stats: {err}") from err

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch the latest stats.

        Session stats are fetched on every poll. All-time stats and the
        discovered-model count refresh at most every
        ALLTIME_REFRESH_INTERVAL seconds, and device info (static
        hardware) is fetched once. Due fetches run concurrently with the
        session fetch so a slow endpoint cannot stack timeouts serially.
        A transient all-time failure keeps the previous data instead of
        failing the whole update.
        """
        now = time.monotonic()
        alltime_due = (
            self._alltime_data is None
            or now - self._alltime_fetched_at >= ALLTIME_REFRESH_INTERVAL
        )
        device_due = self._device_info_data is None and (
            now - self._device_info_fetched_at >= ALLTIME_REFRESH_INTERVAL
        )
        models_due = now - self._models_fetched_at >= MODELS_REFRESH_INTERVAL
        usage_due = now - self._usage_fetched_at >= ALLTIME_REFRESH_INTERVAL
        settings_due = now - self._settings_fetched_at >= ALLTIME_REFRESH_INTERVAL

        fetches: list[tuple[str, Any]] = [
            (
                "session",
                async_fetch_stats(
                    self.hass,
                    self.host,
                    self.port,
                    self.api_key,
                    use_https=self.use_https,
                    verify_ssl=self.verify_ssl,
                ),
            )
        ]
        if alltime_due:
            fetches.append(
                (
                    "alltime",
                    async_fetch_stats(
                        self.hass,
                        self.host,
                        self.port,
                        self.api_key,
                        scope="alltime",
                        use_https=self.use_https,
                        verify_ssl=self.verify_ssl,
                    ),
                )
            )
        if device_due:
            fetches.append(
                (
                    "device",
                    async_fetch_json(
                        self.hass,
                        self.host,
                        self.port,
                        self.api_key,
                        DEVICE_INFO_PATH,
                        use_https=self.use_https,
                        verify_ssl=self.verify_ssl,
                    ),
                )
            )
        if models_due:
            fetches.append(
                (
                    "models",
                    async_fetch_json(
                        self.hass,
                        self.host,
                        self.port,
                        self.api_key,
                        MODELS_PATH,
                        use_https=self.use_https,
                        verify_ssl=self.verify_ssl,
                    ),
                )
            )

        if usage_due:
            fetches.append(
                (
                    "usage",
                    async_fetch_json(
                        self.hass,
                        self.host,
                        self.port,
                        self.api_key,
                        USAGE_PATH,
                        use_https=self.use_https,
                        verify_ssl=self.verify_ssl,
                    ),
                )
            )
        if settings_due:
            fetches.append(
                (
                    "settings",
                    async_fetch_json(
                        self.hass,
                        self.host,
                        self.port,
                        self.api_key,
                        SETTINGS_PATH,
                        use_https=self.use_https,
                        verify_ssl=self.verify_ssl,
                    ),
                )
            )

        results = await asyncio.gather(
            *(coro for _, coro in fetches), return_exceptions=True
        )
        by_label = dict(zip((label for label, _ in fetches), results, strict=True))

        session_result = by_label["session"]
        if isinstance(session_result, BaseException):
            self._raise_fetch_error(session_result)
        data = session_result

        if alltime_due:
            alltime_result = by_label["alltime"]
            if isinstance(alltime_result, BaseException):
                if isinstance(alltime_result, asyncio.CancelledError):
                    raise alltime_result
                if isinstance(alltime_result, aiohttp.ClientResponseError) and (
                    alltime_result.status in (401, 403)
                ):
                    raise ConfigEntryAuthFailed(
                        "Authentication failed; check the oMLX API key"
                    ) from alltime_result
                if self._alltime_data is None:
                    self._record_failure()
                    raise UpdateFailed(
                        f"Error fetching oMLX stats: {alltime_result}"
                    ) from alltime_result
                _LOGGER.debug(
                    "All-time stats refresh failed, keeping previous data: %s",
                    alltime_result,
                )
            else:
                self._alltime_data = alltime_result
            self._alltime_fetched_at = now

        if device_due:
            device_result = by_label["device"]
            if isinstance(device_result, BaseException):
                if isinstance(device_result, asyncio.CancelledError):
                    raise device_result
                _LOGGER.debug("Device info fetch failed: %s", device_result)
            else:
                device_result.pop("owner_hash", None)
                self._device_info_data = device_result
            self._device_info_fetched_at = now

        if models_due:
            models_result = by_label["models"]
            if isinstance(models_result, BaseException):
                if isinstance(models_result, asyncio.CancelledError):
                    raise models_result
                _LOGGER.debug("Models fetch failed: %s", models_result)
            else:
                models = models_result.get("models")
                if isinstance(models, list):
                    self._models_total = len(models)
                    self._model_ids = [
                        model["id"]
                        for model in models
                        if isinstance(model, dict)
                        and isinstance(model.get("id"), str)
                        and model["id"]
                    ]
            self._models_fetched_at = now

        active_models = data.get("active_models")
        models_list = (
            active_models.get("models") if isinstance(active_models, dict) else None
        )
        self._models_loaded = isinstance(models_list, list) and len(models_list) > 0
        if isinstance(models_list, list):
            data["total_prefilling_requests"] = sum(
                len(model["prefilling"])
                for model in models_list
                if isinstance(model, dict)
                and isinstance(model.get("prefilling"), list)
            )
            data["total_generating_requests"] = sum(
                len(model["generating"])
                for model in models_list
                if isinstance(model, dict)
                and isinstance(model.get("generating"), list)
            )

        # Today's usage aggregates and read-only settings: same 5-minute
        # cadence as all-time stats; failures keep previous data.
        if usage_due:
            usage_result = by_label["usage"]
            if isinstance(usage_result, BaseException):
                if isinstance(usage_result, asyncio.CancelledError):
                    raise usage_result
                _LOGGER.debug("Usage fetch failed: %s", usage_result)
            else:
                totals = usage_result.get("totals")
                if isinstance(totals, dict):
                    self._usage_today_data = totals
            self._usage_fetched_at = now

        if settings_due:
            settings_result = by_label["settings"]
            if isinstance(settings_result, BaseException):
                if isinstance(settings_result, asyncio.CancelledError):
                    raise settings_result
                _LOGGER.debug("Settings fetch failed: %s", settings_result)
            else:
                self._settings_data = settings_result
            self._settings_fetched_at = now

        if self._consecutive_failures:
            self._reset_failure_state()
        self.update_interval = timedelta(seconds=self._current_interval())

        runtime_cache = data.get("runtime_cache")
        if isinstance(runtime_cache, dict):
            disk_max = runtime_cache.get("disk_max_bytes")
            total_size = runtime_cache.get("total_size_bytes")
            if (
                isinstance(disk_max, (int, float))
                and not isinstance(disk_max, bool)
                and math.isfinite(disk_max)
                and isinstance(total_size, (int, float))
                and not isinstance(total_size, bool)
                and math.isfinite(total_size)
            ):
                data["ssd_cache_free_bytes"] = max(0, disk_max - total_size)

        data["alltime"] = self._alltime_data
        data["device_info"] = self._device_info_data
        data["models_total"] = self._models_total
        data["usage_today"] = self._usage_today_data
        data["settings"] = self._settings_data
        return data
