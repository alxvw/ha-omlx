"""Conversation agent backed by an oMLX server's OpenAI-compatible API."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
from contextlib import aclosing
from typing import Any, Literal

try:
    import probatio
except ImportError:  # HA versions before the probatio migration
    probatio = None  # type: ignore[assignment]
    try:
        from voluptuous_openapi import convert as _convert_schema
    except ImportError:  # Neither converter available (broken env only)
        _convert_schema = None  # type: ignore[assignment]
else:
    _convert_schema = None

from homeassistant.components import conversation
from homeassistant.components.conversation import (
    AssistantContent,
    ChatLog,
    ConversationEntity,
    ConversationEntityFeature,
    SystemContent,
    ToolResultContent,
    UserContent,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

try:
    from homeassistant.helpers.llm import LLM_API_ASSIST as LLM_API_HA
except ImportError:  # HA builds that only expose the new API id
    from homeassistant.helpers.llm import LLM_API_HOME_ASSISTANT as LLM_API_HA
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import OMLXDataUpdateCoordinator

MAX_TOOL_ITERATIONS = 5
MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024
_UNSUPPORTED_SCHEMA_KEYS = {"oneOf", "anyOf", "allOf", "enum", "not"}

_LOGGER = logging.getLogger(__name__)


def _tool_schema(parameters, custom_serializer) -> dict[str, Any]:
    """Convert an HA tool parameters schema to an OpenAI JSON schema."""
    if probatio is not None:
        return probatio.to_openapi(
            parameters,
            custom_serializer=custom_serializer,
            openapi_version="3.1.0",
        )
    if _convert_schema is None:  # pragma: no cover - broken env only
        raise ImportError(
            "neither probatio nor voluptuous_openapi is available"
        )
    return _convert_schema(parameters, custom_serializer=custom_serializer)


def _format_tool(tool, custom_serializer) -> dict[str, Any]:
    """Convert an HA LLM tool to OpenAI chat-completions format."""
    schema = _tool_schema(tool.parameters, custom_serializer)
    schema = {
        key: value
        for key, value in schema.items()
        if key not in _UNSUPPORTED_SCHEMA_KEYS
    }
    function: dict[str, Any] = {"name": tool.name, "parameters": schema}
    if tool.description:
        function["description"] = tool.description
    return {"type": "function", "function": function}


def _read_attachment(path: Any) -> bytes | None:
    """Read an attachment, refusing images above the size cap or empty files."""
    stat = getattr(path, "stat", None)
    if stat is not None and stat().st_size > MAX_ATTACHMENT_BYTES:
        _LOGGER.debug("Skipping oversized image attachment: %s", path)
        return None
    data = path.read_bytes()
    if not data:
        _LOGGER.debug("Skipping empty image attachment: %s", path)
        return None
    return data


async def _user_message(
    content: UserContent,
    attachment_cache: dict[int, dict[str, Any] | None] | None,
) -> dict[str, Any]:
    """Convert one user content item (incl. image attachments) to a message."""
    if not content.attachments:
        return {"role": "user", "content": content.content}
    parts: list[dict[str, Any]] = []
    if content.content:
        parts.append({"type": "text", "text": content.content})
    for attachment in content.attachments:
        if not attachment.mime_type.startswith("image/"):
            continue
        # Files are re-read on every tool round otherwise;
        # the cache (keyed by attachment identity, scoped to
        # one user turn) avoids repeating the I/O + base64.
        cache_key = id(attachment)
        if attachment_cache is not None and cache_key in attachment_cache:
            part = attachment_cache[cache_key]
        else:
            try:
                data = await asyncio.to_thread(_read_attachment, attachment.path)
            except OSError:
                part = None
            else:
                part = (
                    None
                    if data is None
                    else {
                        "type": "image_url",
                        "image_url": {
                            "url": (
                                f"data:{attachment.mime_type};base64,"
                                f"{base64.b64encode(data).decode()}"
                            ),
                        },
                    }
                )
            if attachment_cache is not None:
                attachment_cache[cache_key] = part
        if part is not None:
            parts.append(part)
    return {"role": "user", "content": parts or content.content}


def _tool_result_data(content: ToolResultContent) -> Any:
    """Read tool result payload across old and new HA ToolResultContent shapes."""
    result = getattr(content, "result", None)
    if result is not None:
        data = getattr(result, "data", result)
        if (
            getattr(result, "error", False)
            and isinstance(data, dict)
            and "error" not in data
        ):
            return {**data, "error": True}
        return data
    return getattr(content, "tool_result", {})


async def _messages_from_chat_log(
    chat_log: ChatLog,
    attachment_cache: dict[int, dict[str, Any] | None] | None = None,
) -> list[dict[str, Any]]:
    """Convert chat-log content to OpenAI chat-completions messages."""
    messages: list[dict[str, Any]] = []
    for content in chat_log.content:
        if isinstance(content, ToolResultContent):
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": content.tool_call_id,
                    "content": json.dumps(
                        _tool_result_data(content), default=str
                    ),
                }
            )
        elif isinstance(content, AssistantContent):
            message: dict[str, Any] = {
                "role": "assistant",
                "content": content.content or "",
            }
            if content.tool_calls:
                message["tool_calls"] = [
                    {
                        "id": tool_call.id,
                        "type": "function",
                        "function": {
                            "name": tool_call.tool_name,
                            "arguments": json.dumps(tool_call.tool_args),
                        },
                    }
                    for tool_call in content.tool_calls
                ]
            messages.append(message)
        elif isinstance(content, UserContent):
            messages.append(await _user_message(content, attachment_cache))
        elif isinstance(content, SystemContent):
            messages.append({"role": "system", "content": content.content})
    return messages


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Create the conversation agent entity."""
    coordinator: OMLXDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([OMLXConversationEntity(coordinator, entry)])


class OMLXConversationEntity(CoordinatorEntity, ConversationEntity):
    """Conversation agent that chats via the oMLX server, with HA tools."""

    _attr_has_entity_name = True
    _attr_name = "Conversation"
    _attr_supported_features = ConversationEntityFeature.CONTROL
    _attr_supports_streaming = True

    def __init__(
        self, coordinator: OMLXDataUpdateCoordinator, entry: ConfigEntry
    ) -> None:
        """Initialize the conversation entity."""
        super().__init__(coordinator)
        self._config_entry = entry
        self._attr_unique_id = f"{entry.entry_id}_conversation"
        self._attr_device_info = coordinator.device_info

    @property
    def supported_languages(self) -> list[str] | Literal["*"]:
        """Return the languages this agent supports."""
        return "*"

    async def async_added_to_hass(self) -> None:
        """Register this entity as a conversation agent."""
        await super().async_added_to_hass()
        conversation.async_set_agent(self.hass, self._config_entry, self)

    async def async_will_remove_from_hass(self) -> None:
        """Unregister this entity as a conversation agent."""
        conversation.async_unset_agent(self.hass, self._config_entry)
        await super().async_will_remove_from_hass()

    async def _async_handle_message(
        self,
        user_input: conversation.ConversationInput,
        chat_log: ChatLog,
    ) -> conversation.ConversationResult:
        """Process a sentence via the oMLX chat completions API."""
        try:
            await chat_log.async_provide_llm_data(
                user_input.as_llm_context(DOMAIN),
                LLM_API_HA,
                None,
                user_input.extra_system_prompt,
            )
        except conversation.ConverseError as err:
            return err.as_conversation_result()

        model = self.coordinator.conversation_model()
        if model is None:
            raise HomeAssistantError("No model available on the oMLX server")

        tools = (
            [
                _format_tool(
                    tool,
                    getattr(chat_log.llm_api, "custom_serializer", None),
                )
                for tool in chat_log.llm_api.tools
            ]
            if chat_log.llm_api
            else []
        )

        attachment_cache: dict[int, dict[str, Any] | None] = {}
        for iteration in range(MAX_TOOL_ITERATIONS):
            # Last round: stop offering tools so the model answers with the
            # results gathered so far instead of triggering another turn.
            round_tools = tools if iteration < MAX_TOOL_ITERATIONS - 1 else []
            stream = self.coordinator.async_chat_stream(
                model,
                await _messages_from_chat_log(chat_log, attachment_cache),
                round_tools,
            )
            async with aclosing(stream):
                async for _ in chat_log.async_add_delta_content_stream(
                    self.entity_id, stream
                ):
                    pass
            if not chat_log.unresponded_tool_results:
                break
        if chat_log.unresponded_tool_results:
            raise HomeAssistantError("Model exceeded maximum tool iterations")

        return conversation.async_get_result_from_chat_log(user_input, chat_log)
