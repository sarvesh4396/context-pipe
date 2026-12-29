"""Convert messages to and from LangChain. Needs the `langchain` extra."""

from collections.abc import Iterable
from typing import Any

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    BaseMessageChunk,
    HumanMessage,
    SystemMessage,
    ToolMessage,
    message_chunk_to_message,
)

from context_pipe.schemas import Message, Role, ToolCall

EXTRA_FIELDS_KEY = "langchain"
# LangChain marks developer messages with this key on a SystemMessage.
OPENAI_ROLE_KEY = "__openai_role__"

_ROLES: dict[type[BaseMessage], Role] = {
    HumanMessage: Role.USER,
    AIMessage: Role.ASSISTANT,
    SystemMessage: Role.SYSTEM,
    ToolMessage: Role.TOOL,
}


def from_langchain(messages: Iterable[BaseMessage]) -> list[Message]:
    """Convert LangChain messages.

    Fields without an equivalent, such as `name` and `usage_metadata`, are stored in
    `metadata` and restored by `to_langchain`. The `artifact` of a tool message is
    dropped, because it can be any Python object.

    Raises:
        TypeError: If a message is not a human, AI, system or tool message.
    """
    return [_from_langchain(message) for message in messages]


def to_langchain(messages: Iterable[Message]) -> list[BaseMessage]:
    """Convert messages to LangChain messages."""
    return [_to_langchain(message) for message in messages]


def _from_langchain(message: BaseMessage) -> Message:
    if isinstance(message, BaseMessageChunk):
        message = message_chunk_to_message(message)
    role = next((role for cls, role in _ROLES.items() if isinstance(message, cls)), None)
    if role is None:
        raise TypeError(f"Cannot convert {type(message).__name__}")
    if message.additional_kwargs.get(OPENAI_ROLE_KEY) == "developer":
        role = Role.DEVELOPER

    extra = message.model_dump(
        mode="json",
        exclude={"type", "content", "id", "tool_calls", "tool_call_id", "artifact"},
        exclude_defaults=True,
    )
    options: dict[str, Any] = {"metadata": {EXTRA_FIELDS_KEY: extra} if extra else {}}
    if message.id is not None:
        options["id"] = message.id
    if isinstance(message, AIMessage):
        options["tool_calls"] = [
            ToolCall(id=call["id"], name=call["name"], args=call["args"]) for call in message.tool_calls
        ]
    if isinstance(message, ToolMessage):
        options["tool_call_id"] = message.tool_call_id

    content: str | list[dict[str, Any]]
    if isinstance(message.content, str):
        content = message.content
    else:
        content = [{"type": "text", "text": block} if isinstance(block, str) else block for block in message.content]
    return Message(role, content, **options)


def _to_langchain(message: Message) -> BaseMessage:
    fields: dict[str, Any] = {**message.metadata.get(EXTRA_FIELDS_KEY, {}), "content": message.content}
    fields["id"] = message.id
    match message.role:
        case Role.USER:
            return HumanMessage(**fields)
        case Role.ASSISTANT:
            return AIMessage(**fields, tool_calls=message.tool_calls)
        case Role.TOOL:
            return ToolMessage(**fields, tool_call_id=message.tool_call_id)
        case Role.DEVELOPER:
            extra = {**fields.pop("additional_kwargs", {}), OPENAI_ROLE_KEY: "developer"}
            return SystemMessage(**fields, additional_kwargs=extra)
        case Role.SYSTEM:
            return SystemMessage(**fields)


__all__ = ["from_langchain", "to_langchain"]
