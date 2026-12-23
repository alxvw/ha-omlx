"""API client and data coordinator for oMLX."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import time
from collections.abc import AsyncGenerator
from datetime import timedelta
from typing import Any, NamedTuple, NoReturn
from urllib.parse import urlsplit

import aiohttp
from aiohttp.http_exceptions import LineTooLong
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
    BINARY_UNIT_BASE,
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
    DEFAULT_PORT,
    DEFAULT_UPDATE_INTERVAL,
    DEVICE_INFO_PATH,
    DOMAIN,
    MAX_TCP_PORT,
    MAX_UPDATE_INTERVAL,
    MIN_TCP_PORT,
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
            hostname = (parsed.hostname or "").lower()
        except ValueError:
            return "", None
        try:
            parsed_port = parsed.port
        except ValueError:
            return hostname, None
        return (
            hostname,
            _parse_port(str(parsed_port)) if parsed_port is not None else None,
        )

    value = value.split("/", 1)[0]
    if value.startswith("[") and "]" in value:
        host, _, rest = value[1:].partition("]")
        port = rest[1:] if rest.startswith(":") else ""
        return host.lower(), _parse_port(port)
    if value.count(":") == 1:
        host, _, port = value.partition(":")
        return host.lower(), _parse_port(port)
    return value.lower(), None


def _parse_port(port: str) -> int | None:
    """Return port if it is a usable TCP port, else None."""
    if not port.isascii() or not port.isdigit() or len(port) > len(str(MAX_TCP_PORT)):
        return None
    value = int(port)
    return value if MIN_TCP_PORT <= value <= MAX_TCP_PORT else None


def normalize_host_settings(
    raw_host: Any,
    port: Any,
    use_https: bool,
    port_baseline: Any = DEFAULT_PORT,
) -> tuple[str, Any, bool]:
    """Normalize a host field and resolve pasted URL scheme/port rules."""
    raw = str(raw_host).strip()
    host, url_port = parse_host_port(raw)
    if url_port is not None and port == port_baseline:
        port = url_port
    if "://" in raw:
        use_https = raw.lower().startswith("https://")
    return host, port, use_https


def base_url(host: str, port: int, use_https: bool = False) -> str:
    """Return the server base URL, bracketing IPv6 hosts."""
    netloc = f"[{host}]" if ":" in host and not host.startswith("[") else host
    scheme = "https" if use_https else "http"
    return f"{scheme}://{netloc}:{port}"


class _Connection(NamedTuple):
    """Server connection settings shared by all admin requests."""

    host: str
    port: int
    api_key: str
    use_https: bool
    verify_ssl: bool
    chat_model: str


def _auth_headers(api_key: str) -> dict[str, str]:
    """Return the Authorization header for the main API key (empty when auth is off)."""
    return {"Authorization": f"Bearer {api_key}"} if api_key else {}


def _ssl_kwargs(use_https: bool, verify_ssl: bool) -> dict[str, Any]:
    """Return aiohttp kwargs disabling verification only for opted-out HTTPS."""
    return {"ssl": False} if use_https and not verify_ssl else {}


def _check_response_status(response: Any) -> None:
    """Raise on HTTP errors, including redirects disabled via allow_redirects=False."""
    if 300 <= response.status < 400:
        raise aiohttp.ClientResponseError(
            getattr(response, "request_info", None),
            getattr(response, "history", ()),
            status=response.status,
            message="Unexpected redirect from oMLX",
        )
    response.raise_for_status()


async def async_fetch_json(
    hass: HomeAssistant,
    connection: _Connection,
    path: str,
) -> dict[str, Any]:
    """GET a JSON object from an oMLX admin endpoint."""
    url = f"{base_url(connection.host, connection.port, connection.use_https)}{path}"
    headers = _auth_headers(connection.api_key)
    session = async_get_clientsession(hass)
    ssl_kwargs = _ssl_kwargs(connection.use_https, connection.verify_ssl)

    async with session.get(
        url,
        headers=headers,
        timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
        allow_redirects=False,
        **ssl_kwargs,
    ) as response:
        _check_response_status(response)
        data = await response.json(content_type=None)

    if not isinstance(data, dict):
        raise TypeError("Unexpected response from oMLX")
    return data


async def async_fetch_stats(
    hass: HomeAssistant,
    connection: _Connection,
    scope: str = "session",
) -> dict[str, Any]:
    """Fetch one stats payload from an oMLX server."""
    return await async_fetch_json(hass, connection, f"{STATS_PATH}?scope={scope}")


def value_at(data: dict[str, Any], path: str) -> Any:
    """Read a dotted path from nested stats JSON."""
    value: Any = data
    for key in path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def is_finite_number(value: Any) -> bool:
    """Return True for finite int/float values (bools excluded, no overflow)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def human_bytes(value: Any) -> Any:
    """Format a byte count with the largest fitting binary unit."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return value
    try:
        size = float(value)
    except OverflowError:
        return None
    if not math.isfinite(size):
        return None
    sign = "-" if size < 0 else ""
    size = abs(size)
    unit = "B"
    for next_unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        unit = next_unit
        if size < BINARY_UNIT_BASE:
            break
        size /= BINARY_UNIT_BASE
    else:
        unit = "PiB"
    return f"{sign}{size:.0f} {unit}" if unit == "B" else f"{sign}{size:.2f} {unit}"


def human_count(value: Any) -> Any:
    """Abbreviate a large count with K, M or G."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return value
    if not is_finite_number(value):
        return None
    for unit, size in (("G", 1_000_000_000), ("M", 1_000_000), ("K", 1_000)):
        if abs(value) >= size:
            return f"{value / size:.2f} {unit}"
    return f"{value:.0f}"


def normalize_interval(
    value: Any, default: int = DEFAULT_UPDATE_INTERVAL
) -> int:
    """Clamp a stored or entered interval to the supported range."""
    if isinstance(value, bool):
        return default
    try:
        seconds = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return min(MAX_UPDATE_INTERVAL, max(MIN_UPDATE_INTERVAL, seconds))


def _tool_inputs(fragments: dict[int, dict[str, Any]]) -> list[ToolInput]:
    """Assemble complete ToolInput objects from streamed fragments."""
    tool_inputs: list[ToolInput] = []
    seen_ids: set[str] = set()
    for index in sorted(fragments):
        fragment = fragments[index]
        try:
            if not isinstance(fragment["name"], str) or not fragment["name"]:
                raise TypeError("tool call has no name")
            arguments = json.loads((fragment["arguments"] or "").strip() or "{}")
            if not isinstance(arguments, dict):
                raise TypeError("tool arguments are not an object")
            kwargs: dict[str, Any] = {
                "tool_name": fragment["name"],
                "tool_args": arguments,
            }
            tool_id = fragment["id"]
            if tool_id and tool_id not in seen_ids:
                seen_ids.add(tool_id)
                kwargs["id"] = tool_id
            tool_inputs.append(ToolInput(**kwargs))
        except (TypeError, ValueError, RecursionError) as err:
            raise HomeAssistantError(
                "Model returned an invalid tool call"
            ) from err
    return tool_inputs


def _accumulate_tool_fragments(
    fragments: dict[int, dict[str, Any]], raw_calls: Any
) -> None:
    """Merge one delta's tool-call fragments into the accumulator."""
    if not isinstance(raw_calls, list):
        return
    for position, raw_call in enumerate(raw_calls):
        if not isinstance(raw_call, dict):
            continue
        raw_index = raw_call.get("index", position)
        index = (
            raw_index
            if isinstance(raw_index, int) and not isinstance(raw_index, bool)
            else position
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


def _delta_from_chunk(data_str: bytes) -> tuple[dict[str, Any], Any] | None:
    """Parse one SSE data payload into (delta, finish_reason), or None to skip."""
    try:
        chunk = json.loads(data_str)
    except (ValueError, RecursionError):
        return None
    if isinstance(chunk, dict) and "error" in chunk:
        error = chunk["error"]
        detail = error.get("message") if isinstance(error, dict) else error
        raise HomeAssistantError(f"oMLX chat failed: {detail}")
    choices = chunk.get("choices") if isinstance(chunk, dict) else None
    if not isinstance(choices, list) or not choices:
        return None
    choice = choices[0]
    if not isinstance(choice, dict):
        return None
    delta = choice.get("delta") or {}
    if not isinstance(delta, dict):
        return None
    return delta, choice.get("finish_reason")


def _request_error_message(err: BaseException, failure_prefix: str) -> str:
    """Map a request failure to the user-facing HomeAssistantError text."""
    if isinstance(err, aiohttp.ClientResponseError):
        if err.status in (401, 403):
            return "Authentication failed; check the oMLX API key"
        return f"{failure_prefix} (HTTP {err.status})"
    if isinstance(err, TimeoutError):
        return "The oMLX server did not respond in time"
    return "Could not reach the oMLX server"


class OMLXDataUpdateCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Poll oMLX stats and keep entities in sync."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize the coordinator for a config entry."""
        # Normalize at startup so entries stored by older versions with a
        # pasted "host:port" or bracketed IPv6 host still connect.
        raw_host = str(entry.data[CONF_HOST]).strip()
        self.host, self.port, self.use_https = normalize_host_settings(
            raw_host,
            entry.data[CONF_PORT],
            bool(entry.data.get(CONF_USE_HTTPS, False)),
        )
        self.api_key: str = entry.data.get(CONF_API_KEY, "")
        self.verify_ssl: bool = bool(entry.data.get(CONF_VERIFY_SSL, True))
        # Options (set via the Chat model select entity) win over the
        # reconfigure-time data value; blank in both means automatic.
        self.chat_model: str = str(
            entry.options.get(
                CONF_CHAT_MODEL, entry.data.get(CONF_CHAT_MODEL, "")
            )
            or ""
        ).strip()
        self._connection = _Connection(
            self.host,
            self.port,
            self.api_key,
            self.use_https,
            self.verify_ssl,
            self.chat_model,
        )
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
            ),
            DEFAULT_LOADED_UPDATE_INTERVAL,
        )
        self._models_loaded = False
        self._consecutive_failures = 0
        self._failure_since: float | None = None
        self._post_grace_failures = 0
        self._update_lock = asyncio.Lock()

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
            config_entry=entry,
        )

    def _current_interval(self) -> int:
        """Effective poll interval for the current loaded state."""
        return self._loaded_interval if self._models_loaded else self._idle_interval

    def _reset_failure_state(self) -> None:
        """Clear failure counters and outage grace state."""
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
        headers = _auth_headers(self.api_key)
        session = async_get_clientsession(self.hass)
        ssl_kwargs = _ssl_kwargs(self.use_https, self.verify_ssl)
        try:
            async with session.post(
                url,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=ACTION_TIMEOUT),
                allow_redirects=False,
                **ssl_kwargs,
            ) as response:
                _check_response_status(response)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise HomeAssistantError(
                _request_error_message(err, "oMLX action failed")
            ) from err

        # Actions change throttled data (cleared counters, rescanned
        # models); force those endpoints to refetch on the next refresh.
        # Serialize the invalidation after any in-flight poll so that poll
        # cannot write its pre-action timestamps over this reset.
        async with self._update_lock:
            self._alltime_fetched_at = float("-inf")
            self._models_fetched_at = float("-inf")

    def _loaded_model_ids(self) -> list[str]:
        """Ids of loaded models from the latest stats payload, in order."""
        data = self.data or {}
        active = data.get("active_models")
        models = active.get("models") if isinstance(active, dict) else None
        if not isinstance(models, list):
            return []
        return [
            model_id
            for model in models
            if isinstance(model, dict)
            and isinstance(model_id := model.get("id"), str)
            and model_id
        ]

    def conversation_model(self) -> str | None:
        """Chat model id: configured model, else first loaded/discovered."""
        if self.chat_model:
            return self.chat_model
        loaded = self._loaded_model_ids()
        if loaded:
            return loaded[0]
        return self._model_ids[0] if self._model_ids else None

    def chat_model_options(self) -> list[str]:
        """Dropdown options for chat model: auto, loaded models, discovered."""
        options = ["auto"]
        seen = {"auto"}
        for model_id in (*self._loaded_model_ids(), *self._model_ids):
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
        headers = _auth_headers(self.api_key)
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": True,
        }
        if tools:
            payload["tools"] = tools
        session = async_get_clientsession(self.hass)
        ssl_kwargs = _ssl_kwargs(self.use_https, self.verify_ssl)
        try:
            async with session.post(
                url,
                json=payload,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=CHAT_TIMEOUT),
                allow_redirects=False,
                **ssl_kwargs,
            ) as response:
                _check_response_status(response)
                if response.content_type != "text/event-stream":
                    raise HomeAssistantError(
                        "Unexpected response from oMLX chat"
                    )
                # HA's delta consumers start an assistant message only on this marker.
                yield {"role": "assistant"}
                fragments: dict[int, dict[str, Any]] = {}
                async for line in response.content:
                    if not line.startswith(b"data:"):
                        continue
                    data_str = line[5:].strip()
                    if not data_str or data_str == b"[DONE]":
                        continue
                    parsed = _delta_from_chunk(data_str)
                    if parsed is None:
                        continue
                    delta, finish_reason = parsed
                    content_delta = delta.get("content")
                    if isinstance(content_delta, str) and content_delta:
                        yield {"content": content_delta}
                    reasoning_delta = delta.get("reasoning_content")
                    if isinstance(reasoning_delta, str) and reasoning_delta:
                        yield {"thinking_content": reasoning_delta}
                    _accumulate_tool_fragments(fragments, delta.get("tool_calls"))
                    if finish_reason == "tool_calls" and fragments:
                        yield {"tool_calls": _tool_inputs(fragments)}
                        fragments.clear()
                if fragments:
                    yield {"tool_calls": _tool_inputs(fragments)}
        except LineTooLong as err:
            raise HomeAssistantError("oMLX chat response line too long") from err
        except (aiohttp.ClientError, TimeoutError) as err:
            raise HomeAssistantError(
                _request_error_message(err, "oMLX chat failed")
            ) from err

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

    @staticmethod
    def _raise_if_auth_failed(err: BaseException) -> None:
        """Raise ConfigEntryAuthFailed for HTTP 401/403 responses."""
        if isinstance(err, aiohttp.ClientResponseError) and err.status in (401, 403):
            raise ConfigEntryAuthFailed(
                "Authentication failed; check the oMLX API key"
            ) from err

    def _raise_fetch_error(self, err: BaseException) -> NoReturn:
        """Map a session fetch failure to the proper exception."""
        if isinstance(err, asyncio.CancelledError):
            raise err
        self._raise_if_auth_failed(err)
        self._record_failure()
        raise UpdateFailed(f"Error fetching oMLX stats: {err}") from err

    def _fetch_failed(self, label: str, result: Any) -> bool:
        """Log a swallowed endpoint failure; True when result is an exception.

        Cancellation always propagates; other failures keep stale data.
        """
        if not isinstance(result, BaseException):
            return False
        if isinstance(result, asyncio.CancelledError):
            raise result
        self._raise_if_auth_failed(result)
        _LOGGER.debug("%s fetch failed: %s", label, result)
        return True

    def _store_alltime(self, result: Any, now: float) -> None:
        """Store fresh all-time stats, keeping previous data on failure."""
        if isinstance(result, BaseException):
            if isinstance(result, asyncio.CancelledError):
                raise result
            self._raise_if_auth_failed(result)
            if self._alltime_data is None:
                self._record_failure()
                raise UpdateFailed(
                    f"Error fetching oMLX stats: {result}"
                ) from result
            _LOGGER.debug(
                "All-time stats refresh failed, keeping previous data: %s",
                result,
            )
        else:
            self._alltime_data = result
        self._alltime_fetched_at = now

    def _store_device_info(self, result: Any, now: float) -> None:
        """Cache device info once fetched, stripping the owner hash."""
        if not self._fetch_failed("Device info", result):
            result.pop("owner_hash", None)
            if result:
                self._device_info_data = result
        self._device_info_fetched_at = now

    def _store_models(self, result: Any, now: float) -> None:
        """Refresh the discovered-model count and id list from a payload."""
        if not self._fetch_failed("Models", result):
            models = result.get("models")
            if isinstance(models, list):
                self._model_ids = [
                    model["id"]
                    for model in models
                    if isinstance(model, dict)
                    and isinstance(model.get("id"), str)
                    and model["id"]
                ]
                self._models_total = len(self._model_ids)
        self._models_fetched_at = now

    def _derive_loaded_and_phases(self, data: dict[str, Any]) -> None:
        """Set loaded state and derive loaded/phase counts into the data."""
        active_models = data.get("active_models")
        models_list = (
            active_models.get("models") if isinstance(active_models, dict) else None
        )
        self._models_loaded = False
        if isinstance(models_list, list):
            loaded_models = prefilling = generating = 0
            for model in models_list:
                if not isinstance(model, dict):
                    continue
                model_id = model.get("id")
                if not isinstance(model_id, str) or not model_id:
                    continue
                loaded_models += 1
                phase_list = model.get("prefilling")
                if isinstance(phase_list, list):
                    prefilling += len(phase_list)
                phase_list = model.get("generating")
                if isinstance(phase_list, list):
                    generating += len(phase_list)
            self._models_loaded = loaded_models > 0
            data["loaded_models_count"] = loaded_models
            data["total_prefilling_requests"] = prefilling
            data["total_generating_requests"] = generating

    def _store_usage(self, result: Any, now: float) -> None:
        """Store today's usage totals, keeping previous data on failure."""
        if not self._fetch_failed("Usage", result):
            totals = result.get("totals")
            if isinstance(totals, dict):
                self._usage_today_data = totals
        self._usage_fetched_at = now

    def _store_settings(self, result: Any, now: float) -> None:
        """Store global settings, keeping previous data on failure."""
        if not self._fetch_failed("Settings", result):
            # Keep only the documented read-only fields.
            filtered: dict[str, Any] = {}
            for section, key in (
                ("scheduler", "max_concurrent_requests"),
                ("sampling", "max_context_window"),
                ("idle_timeout", "idle_timeout_seconds"),
            ):
                section_data = result.get(section)
                if isinstance(section_data, dict) and key in section_data:
                    filtered.setdefault(section, {})[key] = section_data[key]
            if filtered:
                self._settings_data = filtered
        self._settings_fetched_at = now

    @staticmethod
    def _derive_ssd_free(data: dict[str, Any]) -> None:
        """Derive SSD cache free bytes from the session runtime cache."""
        runtime_cache = data.get("runtime_cache")
        if isinstance(runtime_cache, dict):
            disk_max = runtime_cache.get("disk_max_bytes")
            total_size = runtime_cache.get("total_size_bytes")
            if is_finite_number(disk_max) and is_finite_number(total_size):
                data["ssd_cache_free_bytes"] = max(0, disk_max - total_size)

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch the latest stats.

        Session stats are fetched on every poll. All-time stats and the
        discovered-model count refresh at most every
        ALLTIME_REFRESH_INTERVAL seconds, and device info (static
        hardware) is fetched once. Due fetches run concurrently with the
        session fetch so a slow endpoint cannot stack timeouts serially.
        A transient all-time failure keeps the previous data instead of
        failing the whole update. Concurrent polls are serialized.
        """
        async with self._update_lock:
            return await self._async_update_data_locked()

    async def _async_update_data_locked(self) -> dict[str, Any]:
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
            ("session", async_fetch_stats(self.hass, self._connection))
        ]
        if alltime_due:
            fetches.append(
                (
                    "alltime",
                    async_fetch_stats(self.hass, self._connection, scope="alltime"),
                )
            )
        for due, label, path in (
            (device_due, "device", DEVICE_INFO_PATH),
            (models_due, "models", MODELS_PATH),
            (usage_due, "usage", USAGE_PATH),
            (settings_due, "settings", SETTINGS_PATH),
        ):
            if due:
                fetches.append(
                    (
                        label,
                        async_fetch_json(self.hass, self._connection, path),
                    )
                )

        results = await asyncio.gather(
            *(coro for _, coro in fetches), return_exceptions=True
        )
        by_label = dict(zip((label for label, _ in fetches), results, strict=True))

        # Propagate cancellation/auth from any endpoint before storing.
        for result in results:
            if isinstance(result, asyncio.CancelledError):
                raise result
        for result in results:
            if isinstance(result, BaseException):
                self._raise_if_auth_failed(result)

        # Store throttled results even if the session fetch fails so
        # failure probes do not refetch endpoints that already succeeded.
        if device_due:
            self._store_device_info(by_label["device"], now)
        if models_due:
            self._store_models(by_label["models"], now)
        # Today's usage aggregates and read-only settings: same 5-minute
        # cadence as all-time stats; failures keep previous data.
        if usage_due:
            self._store_usage(by_label["usage"], now)
        if settings_due:
            self._store_settings(by_label["settings"], now)
        if alltime_due:
            self._store_alltime(by_label["alltime"], now)

        session_result = by_label["session"]
        if isinstance(session_result, BaseException):
            self._raise_fetch_error(session_result)
        data = session_result

        self._derive_loaded_and_phases(data)

        if self._consecutive_failures:
            self._reset_failure_state()
        self.update_interval = timedelta(seconds=self._current_interval())

        self._derive_ssd_free(data)

        data["alltime"] = self._alltime_data
        data["device_info"] = self._device_info_data
        data["models_total"] = self._models_total
        data["usage_today"] = self._usage_today_data
        data["settings"] = self._settings_data
        return data
