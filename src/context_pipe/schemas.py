"""Data structures for conversations, messages and summaries."""

import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Any, Self, TypedDict
from uuid import uuid4

CHARS_PER_TOKEN = 4
SUMMARY_PREFIX = "Summary of the conversation so far:"


def estimate_tokens(text: str) -> int:
    """Estimate the token count of a text at about four characters per token."""
    return -(-len(text) // CHARS_PER_TOKEN)


def _new_id() -> str:
    return uuid4().hex


def _now() -> datetime:
    return datetime.now(UTC)


class Role(Enum):
    """Who a message is from."""

    SYSTEM = "system"
    DEVELOPER = "developer"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


INSTRUCTION_ROLES = frozenset({Role.SYSTEM, Role.DEVELOPER})


class ToolCall(TypedDict):
    """A tool call requested by the assistant."""

    id: str | None
    name: str
    args: dict[str, Any]


@dataclass
class Message:
    """A single message.

    Attributes:
        role: Who the message is from.
        content: Text, or a list of content blocks such as `{"type": "text", "text": "Hi"}`.
        token_count: Number of tokens. Backends fill it in when it is None.
        id: Unique identifier.
        metadata: Extra data to store with the message. Must be JSON-serializable.
        created_at: When the message was created, in UTC.
        is_summarized: Whether a summary has replaced this message in the active context.
        tool_calls: Tools the assistant asked to run.
        tool_call_id: For a tool message, the ID of the call it answers.
    """

    role: Role
    content: str | list[dict[str, Any]]
    token_count: int | None = None
    id: str = field(default_factory=_new_id)
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=_now)
    is_summarized: bool = False
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str | None = None

    @property
    def text(self) -> str:
        """The text of the message, without images or other non-text blocks."""
        if isinstance(self.content, str):
            return self.content
        return "\n".join(block["text"] for block in self.content if isinstance(block.get("text"), str))

    @property
    def countable_text(self) -> str:
        """The text that takes up context: the message text plus any tool calls."""
        # ponytail: images and other non-text blocks count as zero; set token_count for those.
        return self.text + (json.dumps(self.tool_calls) if self.tool_calls else "")

    @property
    def tokens(self) -> int:
        """The token count, estimated if it has not been set."""
        return estimate_tokens(self.countable_text) if self.token_count is None else self.token_count

    def to_openai(self) -> dict[str, Any]:
        """Return the message in the OpenAI chat format."""
        result: dict[str, Any] = {"role": self.role.value, "content": self.content}
        if self.tool_calls:
            result["tool_calls"] = [
                {
                    "id": call["id"],
                    "type": "function",
                    "function": {"name": call["name"], "arguments": json.dumps(call["args"])},
                }
                for call in self.tool_calls
            ]
        if self.tool_call_id is not None:
            result["tool_call_id"] = self.tool_call_id
        return result


@dataclass
class Summary:
    """A summary that replaces older messages in the active context.

    Each summary also covers the one before it, so only the latest is needed.

    Attributes:
        text: The summary.
        first_message_id: ID of the first message summarized.
        last_message_id: ID of the last message summarized.
        token_count: Number of tokens. Backends fill it in when it is None.
        id: Unique identifier.
        created_at: When the summary was created, in UTC.
    """

    text: str
    first_message_id: str | None = None
    last_message_id: str | None = None
    token_count: int | None = None
    id: str = field(default_factory=_new_id)
    created_at: datetime = field(default_factory=_now)

    @property
    def tokens(self) -> int:
        """The token count, estimated if it has not been set."""
        return estimate_tokens(self.text) if self.token_count is None else self.token_count


@dataclass(frozen=True)
class ConversationInfo:
    """An entry in a list of conversations, without the messages."""

    id: str
    user_id: str
    created_at: datetime
    updated_at: datetime


@dataclass
class Conversation:
    """Messages and their summaries.

    Attributes:
        id: Unique identifier.
        messages: Every stored message, oldest first, including summarized ones.
        summaries: Every summary, oldest first.
        version: Number of times the conversation has been saved. Used to detect
            conflicting writes; do not change it.
        user_id: The user the conversation is listed under. Set it on creation only.
        created_at: When the conversation was created, in UTC.
        updated_at: When the conversation was last saved, in UTC.
    """

    id: str = field(default_factory=_new_id)
    messages: list[Message] = field(default_factory=list)
    summaries: list[Summary] = field(default_factory=list)
    version: int = 0
    user_id: str | None = None
    created_at: datetime = field(default_factory=_now)
    updated_at: datetime = field(default_factory=_now)

    @property
    def active_messages(self) -> list[Message]:
        """Messages that no summary has replaced."""
        return [message for message in self.messages if not message.is_summarized]

    @property
    def latest_summary(self) -> Summary | None:
        """The most recent summary, or None."""
        return self.summaries[-1] if self.summaries else None

    @property
    def total_tokens(self) -> int:
        """Tokens in the active context: the latest summary plus the active messages."""
        summary = self.latest_summary
        return (summary.tokens if summary else 0) + sum(m.tokens for m in self.active_messages)

    def to_messages(self, max_tokens: int | None = None) -> list[dict[str, Any]]:
        """Build the message list for an LLM call, in the OpenAI chat format.

        The list holds system and developer messages, then the latest summary, then
        the remaining active messages.

        Args:
            max_tokens: Drop the oldest messages until the rest fit. Instructions and
                the summary are always kept, even if they exceed the limit alone. A tool
                result is never kept without the call it answers.
        """
        active = self.active_messages
        instructions = [m for m in active if m.role in INSTRUCTION_ROLES]
        history = [m for m in active if m.role not in INSTRUCTION_ROLES]
        summary = self.latest_summary

        if max_tokens is not None:
            remaining = max_tokens - sum(m.tokens for m in instructions) - (summary.tokens if summary else 0)
            start = tail_start(history, remaining)
            while 0 < start < len(history) and history[start].role is Role.TOOL:
                start += 1
            history = history[start:]

        result = [m.to_openai() for m in instructions]
        if summary:
            result.append({"role": "user", "content": f"{SUMMARY_PREFIX}\n{summary.text}"})
        return result + [m.to_openai() for m in history]

    def to_dict(self) -> dict[str, Any]:
        """Return the conversation as JSON-compatible data."""
        data = asdict(self)
        data["created_at"] = self.created_at.isoformat()
        data["updated_at"] = self.updated_at.isoformat()
        for message in data["messages"]:
            message["role"] = message["role"].value
            message["created_at"] = message["created_at"].isoformat()
        for summary in data["summaries"]:
            summary["created_at"] = summary["created_at"].isoformat()
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        """Rebuild a conversation from the output of `to_dict`."""
        return cls(
            id=data["id"],
            version=data["version"],
            user_id=data["user_id"],
            created_at=datetime.fromisoformat(data["created_at"]),
            updated_at=datetime.fromisoformat(data["updated_at"]),
            messages=[
                Message(**{**m, "role": Role(m["role"]), "created_at": datetime.fromisoformat(m["created_at"])})
                for m in data["messages"]
            ],
            summaries=[
                Summary(**{**s, "created_at": datetime.fromisoformat(s["created_at"])}) for s in data["summaries"]
            ],
        )


def tail_start(messages: list[Message], max_tokens: int) -> int:
    """Return the index where the longest run of latest messages within `max_tokens` starts."""
    start = len(messages)
    while start > 0 and messages[start - 1].tokens <= max_tokens:
        start -= 1
        max_tokens -= messages[start].tokens
    return start
