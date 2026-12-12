"""Conversation agent backed by an oMLX server's OpenAI-compatible API."""

from __future__ import annotations

import asyncio
import base64
import json
from typing import Any, Literal

try:
    import probatio
except ImportError:  # HA versions before the probatio migration
    probatio = None  # type: ignore[assignment]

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
from homeassistant.helpers.llm import ToolInput

try:
    from homeassistant.helpers.llm import LLM_API_HOME_ASSISTANT
except ImportError:  # HA versions before the built-in LLM API id rename
    from homeassistant.helpers.llm import LLM_API_ASSIST as LLM_API_HOME_ASSISTANT
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import OMLXDataUpdateCoordinator

MAX_TOOL_ITERATIONS = 5
_UNSUPPORTED_SCHEMA_KEYS = {"oneOf", "anyOf", "allOf", "enum", "not"}


def _tool_schema(parameters, custom_serializer) -> dict[str, Any]:
    """Convert an HA tool parameters schema to an OpenAI JSON schema."""
    if probatio is not None:
        return probatio.to_openapi(
            parameters,
            custom_serializer=custom_serializer,
            openapi_version="3.1.0",
        )
    from voluptuous_openapi import convert

    return convert(parameters, custom_serializer=custom_serializer)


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


async def _messages_from_chat_log(chat_log: ChatLog) -> list[dict[str, Any]]:
    """Convert chat-log content to OpenAI chat-completions messages."""
    messages: list[dict[str, Any]] = []
    for content in chat_log.content:
        if isinstance(content, ToolResultContent):
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": content.tool_call_id,
                    "content": json.dumps(content.result.data, default=str),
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
            if content.attachments:
                parts: list[dict[str, Any]] = []
                if content.content:
                    parts.append({"type": "text", "text": content.content})
                for attachment in content.attachments:
                    if not attachment.mime_type.startswith("image/"):
                        continue
                    try:
                        data = await asyncio.to_thread(
                            attachment.path.read_bytes
                        )
                    except OSError:
                        continue
                    parts.append(
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": (
                                    f"data:{attachment.mime_type};base64,"
                                    f"{base64.b64encode(data).decode()}"
                                )
                            },
                        }
                    )
                messages.append(
                    {"role": "user", "content": parts or content.content}
                )
            else:
                messages.append({"role": "user", "content": content.content})
        elif isinstance(content, SystemContent):
            messages.append({"role": "system", "content": content.content})
    return messages


def _assistant_content_from_response(
    agent_id: str, response: dict[str, Any]
) -> AssistantContent:
    """Build assistant content (incl. tool calls) from a completions reply."""
    try:
        choice = response["choices"][0]["message"]
        if not isinstance(choice, dict):
            raise TypeError("message is not an object")
    except (KeyError, IndexError, TypeError) as err:
        raise HomeAssistantError(
            "Unexpected response from the oMLX server"
        ) from err

    tool_calls: list[ToolInput] = []
    for raw_call in choice.get("tool_calls") or []:
        try:
            function = raw_call["function"]
            arguments = function.get("arguments") or "{}"
            tool_args = (
                arguments
                if isinstance(arguments, dict)
                else json.loads(arguments)
            )
            if not isinstance(tool_args, dict):
                raise TypeError("tool arguments are not an object")
            kwargs: dict[str, Any] = {
                "tool_name": function["name"],
                "tool_args": tool_args,
            }
            if raw_id := raw_call.get("id"):
                kwargs["id"] = raw_id
            tool_calls.append(ToolInput(**kwargs))
        except (AttributeError, KeyError, TypeError, ValueError) as err:
            raise HomeAssistantError(
                "Model returned an invalid tool call"
            ) from err

    return AssistantContent(
        agent_id=agent_id,
        content=choice.get("content") or "",
        tool_calls=tool_calls or None,
    )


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

    def __init__(
        self, coordinator: OMLXDataUpdateCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._config_entry = entry
        self._attr_unique_id = f"{entry.entry_id}_conversation"
        self._attr_device_info = coordinator.device_info

    @property
    def supported_languages(self) -> list[str] | Literal["*"]:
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
                LLM_API_HOME_ASSISTANT,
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

        for _ in range(MAX_TOOL_ITERATIONS):
            response = await self.coordinator.async_chat_completion(
                model, await _messages_from_chat_log(chat_log), tools
            )
            assistant_content = _assistant_content_from_response(
                self.entity_id, response
            )
            async for _ in chat_log.async_add_assistant_content(
                assistant_content
            ):
                pass
            if not assistant_content.tool_calls:
                break

        return conversation.async_get_result_from_chat_log(user_input, chat_log)
