"""Decides when and what to compact."""

import asyncio
import inspect
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import Enum
from typing import Literal

from context_pipe.compactors import AbstractCompactor
from context_pipe.schemas import INSTRUCTION_ROLES, SUMMARY_PREFIX, Conversation, Message, Role, Summary, tail_start

ContextSize = tuple[Literal["tokens", "messages"], int]
"""An amount of context: `("tokens", 4000)` or `("messages", 20)`."""

Summarizer = AbstractCompactor | Callable[[list[Message]], str] | Callable[[list[Message]], Awaitable[str]]
"""A compactor, or a sync or async function from messages to summary text."""


class WipeMode(Enum):
    """What happens to messages after they are summarized."""

    WIPE = "wipe"
    """Delete them."""
    KEEP = "keep"
    """Keep them in storage, marked as summarized and left out of LLM calls."""


@dataclass(frozen=True)
class CompactionPolicy:
    """When to compact, and how much to leave alone.

    Attributes:
        trigger: Compact when the active context reaches this size. With a list, any one is enough.
        keep: How much of the latest history to leave as it is.
        wipe_mode: Whether summarized messages stay in storage.
    """

    trigger: ContextSize | list[ContextSize] = ("tokens", 4000)
    keep: ContextSize = ("messages", 20)
    wipe_mode: WipeMode = WipeMode.KEEP

    def __post_init__(self) -> None:
        """Reject sizes that are malformed or could never compact anything."""
        if not self.triggers:
            raise ValueError("trigger must not be empty")
        for unit, amount in [*self.triggers, self.keep]:
            if unit not in ("tokens", "messages"):
                raise ValueError(f"unit must be 'tokens' or 'messages', got {unit!r}")
            if amount < 0:
                raise ValueError("amounts must not be negative")
        for unit, amount in self.triggers:
            if unit == self.keep[0] and amount <= self.keep[1]:
                raise ValueError(f"trigger must be larger than keep, got {amount} and {self.keep[1]} {unit}")

    @property
    def triggers(self) -> list[ContextSize]:
        """The triggers as a list."""
        return self.trigger if isinstance(self.trigger, list) else [self.trigger]


class CompactionEngine:
    """Replaces older messages with a summary when a conversation grows too large.

    System and developer messages are never summarized.
    """

    def __init__(self, policy: CompactionPolicy, compactor: Summarizer) -> None:
        """Set the policy, and the compactor or function that writes summaries."""
        self.policy = policy
        self.compactor = compactor

    def should_compact(self, conversation: Conversation) -> bool:
        """Return True if a trigger is reached and there are messages to summarize."""
        sizes = {"tokens": conversation.total_tokens, "messages": len(_history(conversation))}
        is_triggered = any(sizes[unit] >= amount for unit, amount in self.policy.triggers)
        return is_triggered and bool(self._select(conversation))

    def compact(self, conversation: Conversation) -> bool:
        """Compact the conversation in place if needed.

        Returns:
            True if it was compacted.

        Raises:
            TypeError: If the compactor is an async function. Use `acompact` for those.
            ValueError: If the summary is empty. The conversation is left unchanged.
        """
        if not self.should_compact(conversation):
            return False
        selected = self._select(conversation)
        messages = _with_previous_summary(conversation, selected)
        if isinstance(self.compactor, AbstractCompactor):
            text = self.compactor.summarize(messages)
        else:
            result = self.compactor(messages)
            if inspect.isawaitable(result):
                if inspect.iscoroutine(result):
                    result.close()
                raise TypeError("The compactor is async; use the async methods")
            text = result
        self._apply(conversation, selected, text)
        return True

    async def acompact(self, conversation: Conversation) -> bool:
        """Compact the conversation in place if needed (async).

        A sync function runs in a thread, so it does not block the event loop.

        Returns:
            True if it was compacted.

        Raises:
            ValueError: If the summary is empty. The conversation is left unchanged.
        """
        if not self.should_compact(conversation):
            return False
        selected = self._select(conversation)
        messages = _with_previous_summary(conversation, selected)
        if isinstance(self.compactor, AbstractCompactor):
            text = await self.compactor.asummarize(messages)
        else:
            result: str | Awaitable[str] = await asyncio.to_thread(self.compactor, messages)
            text = result if isinstance(result, str) else await result
        self._apply(conversation, selected, text)
        return True

    def _select(self, conversation: Conversation) -> list[Message]:
        """Return the messages to summarize, without splitting tool calls from their results."""
        history = _history(conversation)
        unit, amount = self.policy.keep
        cut = max(len(history) - amount, 0) if unit == "messages" else tail_start(history, amount)

        if cut == len(history):
            # The latest tool calls may still be waiting for results.
            start = cut
            while start > 0 and history[start - 1].role is Role.TOOL:
                start -= 1
            answered = {message.tool_call_id for message in history[start:]}
            if start > 0 and any(call["id"] not in answered for call in history[start - 1].tool_calls):
                cut = start - 1
        while 0 < cut < len(history) and history[cut].role is Role.TOOL:
            cut -= 1
        return history[:cut]

    def _apply(self, conversation: Conversation, selected: list[Message], text: str) -> None:
        text = text.strip()
        if not text:
            raise ValueError("The compactor returned an empty summary")
        conversation.summaries.append(
            Summary(text=text, first_message_id=selected[0].id, last_message_id=selected[-1].id)
        )
        for message in selected:
            message.is_summarized = True
        if self.policy.wipe_mode is WipeMode.WIPE:
            conversation.messages = conversation.active_messages


def _history(conversation: Conversation) -> list[Message]:
    return [m for m in conversation.active_messages if m.role not in INSTRUCTION_ROLES]


def _with_previous_summary(conversation: Conversation, selected: list[Message]) -> list[Message]:
    previous = conversation.latest_summary
    if previous is None:
        return selected
    return [Message(Role.USER, f"{SUMMARY_PREFIX}\n{previous.text}"), *selected]


__all__ = ["CompactionEngine", "CompactionPolicy", "ContextSize", "Summarizer", "WipeMode"]
