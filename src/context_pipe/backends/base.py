"""The interface shared by all storage backends."""

import asyncio
import logging
import random
import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any

from context_pipe.engine import CompactionEngine
from context_pipe.schemas import Conversation, ConversationInfo, Message, Role, Summary, estimate_tokens

logger = logging.getLogger(__name__)

MAX_WRITE_ATTEMPTS = 30
MAX_RETRY_DELAY_SECONDS = 0.05
DEFAULT_LIST_LIMIT = 50


class ConflictError(RuntimeError):
    """The stored conversation has changed since it was loaded."""


class AbstractBackend(ABC):
    """Stores conversations, and compacts them as messages are added.

    Every method has an async version with an `a` prefix. Methods that take a
    `conversation_id` use the one given to the constructor when it is left out.

    To write a backend, implement `_read`, `_write`, `_delete`, `_list` and their async versions.
    """

    def __init__(
        self,
        conversation_id: str | None = None,
        *,
        user_id: str | None = None,
        compact_engine: CompactionEngine | None = None,
        token_counter: Callable[[str], int] = estimate_tokens,
    ) -> None:
        """Set the options shared by all backends.

        Args:
            conversation_id: Default conversation for all methods.
            user_id: Owner of the conversations this backend creates, and default for listing.
            compact_engine: Compacts conversations after messages are added. None turns this off.
            token_counter: Counts the tokens in a text. Defaults to a rough estimate.
        """
        self.conversation_id = conversation_id
        self.user_id = user_id
        self.compact_engine = compact_engine
        self.token_counter = token_counter

    # --- Storage, implemented by each backend ---

    @abstractmethod
    def _read(self, conversation_id: str) -> dict[str, Any] | None:
        """Return the stored data, or None if there is none."""

    @abstractmethod
    def _write(self, data: dict[str, Any], expected_version: int) -> bool:
        """Atomically store the data if the stored version is `expected_version`.

        A conversation that is not stored has version 0. Returns False on a mismatch.
        """

    @abstractmethod
    def _delete(self, conversation_id: str) -> None:
        """Delete the stored data, if any."""

    @abstractmethod
    def _list(self, user_id: str, limit: int, offset: int) -> list[ConversationInfo]:
        """Return a user's conversations, most recently updated first."""

    @abstractmethod
    async def _aread(self, conversation_id: str) -> dict[str, Any] | None:
        """Async version of `_read`."""

    @abstractmethod
    async def _awrite(self, data: dict[str, Any], expected_version: int) -> bool:
        """Async version of `_write`."""

    @abstractmethod
    async def _adelete(self, conversation_id: str) -> None:
        """Async version of `_delete`."""

    @abstractmethod
    async def _alist(self, user_id: str, limit: int, offset: int) -> list[ConversationInfo]:
        """Async version of `_list`."""

    # --- Conversations ---

    def create(self, conversation_id: str | None = None, *, user_id: str | None = None) -> Conversation:
        """Store a new, empty conversation. Without any ID, a new one is generated.

        Args:
            conversation_id: ID of the conversation.
            user_id: Owner to list it under. Defaults to the backend's `user_id`.

        Raises:
            ConflictError: If the conversation already exists.
        """
        return self.save(self._new(conversation_id, user_id))

    async def acreate(self, conversation_id: str | None = None, *, user_id: str | None = None) -> Conversation:
        """Async version of `create`."""
        return await self.asave(self._new(conversation_id, user_id))

    def save(self, conversation: Conversation) -> Conversation:
        """Store a conversation and update its version.

        Raises:
            ConflictError: If it has changed in storage since it was loaded.
        """
        data = self._prepare(conversation)
        return self._saved(conversation, self._write(data, conversation.version))

    async def asave(self, conversation: Conversation) -> Conversation:
        """Async version of `save`."""
        data = self._prepare(conversation)
        return self._saved(conversation, await self._awrite(data, conversation.version))

    def load(self, conversation_id: str | None = None) -> Conversation:
        """Return a conversation with its messages and summaries.

        Raises:
            KeyError: If the conversation does not exist.
        """
        resolved_id = self._resolve(conversation_id)
        return self._loaded(resolved_id, self._read(resolved_id))

    async def aload(self, conversation_id: str | None = None) -> Conversation:
        """Async version of `load`."""
        resolved_id = self._resolve(conversation_id)
        return self._loaded(resolved_id, await self._aread(resolved_id))

    def delete(self, conversation_id: str | None = None) -> None:
        """Delete a conversation. Does nothing if it does not exist."""
        self._delete(self._resolve(conversation_id))

    async def adelete(self, conversation_id: str | None = None) -> None:
        """Async version of `delete`."""
        await self._adelete(self._resolve(conversation_id))

    clear = delete
    aclear = adelete

    def exists(self, conversation_id: str | None = None) -> bool:
        """Return True if the conversation exists."""
        return self._read(self._resolve(conversation_id)) is not None

    async def aexists(self, conversation_id: str | None = None) -> bool:
        """Async version of `exists`."""
        return await self._aread(self._resolve(conversation_id)) is not None

    def list_conversations(
        self, user_id: str | None = None, *, limit: int = DEFAULT_LIST_LIMIT, offset: int = 0
    ) -> list[ConversationInfo]:
        """Return a user's conversations without their messages, most recently updated first.

        Args:
            user_id: Whose conversations to list. Defaults to the backend's `user_id`.
            limit: Largest number to return.
            offset: How many to skip, for paging.

        Raises:
            ValueError: If there is no user ID, or `limit` or `offset` is out of range.
        """
        return self._list(self._check_list(user_id, limit, offset), limit, offset)

    async def alist_conversations(
        self, user_id: str | None = None, *, limit: int = DEFAULT_LIST_LIMIT, offset: int = 0
    ) -> list[ConversationInfo]:
        """Async version of `list_conversations`."""
        return await self._alist(self._check_list(user_id, limit, offset), limit, offset)

    # --- Messages ---

    def add_messages(self, messages: Sequence[Message], conversation_id: str | None = None) -> list[Message]:
        """Append messages, creating the conversation if needed, then compact if needed.

        If compaction fails, the messages are still stored. The error is logged and
        compaction is tried again when the next message is added.
        """
        added = self._counted(messages)
        conversation = self._update(lambda c: c.messages.extend(added), conversation_id, create=True)
        if self.compact_engine is not None:
            try:
                if self.compact_engine.compact(conversation):
                    self.save(conversation)
            except ConflictError:
                logger.info("Conversation %s changed during compaction; will retry later", conversation.id)
            except Exception:
                logger.exception("Could not compact conversation %s", conversation.id)
        return added

    async def aadd_messages(self, messages: Sequence[Message], conversation_id: str | None = None) -> list[Message]:
        """Async version of `add_messages`."""
        added = self._counted(messages)
        conversation = await self._aupdate(lambda c: c.messages.extend(added), conversation_id, create=True)
        if self.compact_engine is not None:
            try:
                if await self.compact_engine.acompact(conversation):
                    await self.asave(conversation)
            except ConflictError:
                logger.info("Conversation %s changed during compaction; will retry later", conversation.id)
            except Exception:
                logger.exception("Could not compact conversation %s", conversation.id)
        return added

    def add_message(self, message: Message, conversation_id: str | None = None) -> Message:
        """Append one message. See `add_messages`."""
        return self.add_messages([message], conversation_id)[0]

    async def aadd_message(self, message: Message, conversation_id: str | None = None) -> Message:
        """Async version of `add_message`."""
        return (await self.aadd_messages([message], conversation_id))[0]

    def add_user_message(self, content: str, conversation_id: str | None = None) -> Message:
        """Append a user message."""
        return self.add_message(Message(Role.USER, content), conversation_id)

    async def aadd_user_message(self, content: str, conversation_id: str | None = None) -> Message:
        """Async version of `add_user_message`."""
        return await self.aadd_message(Message(Role.USER, content), conversation_id)

    def add_ai_message(self, content: str, conversation_id: str | None = None) -> Message:
        """Append an assistant message."""
        return self.add_message(Message(Role.ASSISTANT, content), conversation_id)

    async def aadd_ai_message(self, content: str, conversation_id: str | None = None) -> Message:
        """Async version of `add_ai_message`."""
        return await self.aadd_message(Message(Role.ASSISTANT, content), conversation_id)

    def get_messages(self, conversation_id: str | None = None) -> list[Message]:
        """Return every stored message, oldest first. Empty if the conversation does not exist."""
        data = self._read(self._resolve(conversation_id))
        return Conversation.from_dict(data).messages if data else []

    async def aget_messages(self, conversation_id: str | None = None) -> list[Message]:
        """Async version of `get_messages`."""
        data = await self._aread(self._resolve(conversation_id))
        return Conversation.from_dict(data).messages if data else []

    @property
    def messages(self) -> list[Message]:
        """The messages of the default conversation."""
        return self.get_messages()

    # --- Summaries and token counts ---

    def add_summary(self, summary: Summary, conversation_id: str | None = None) -> Summary:
        """Append a summary, which becomes the one sent to the LLM.

        Raises:
            KeyError: If the conversation does not exist.
        """
        self._update(lambda c: c.summaries.append(summary), conversation_id)
        return summary

    async def aadd_summary(self, summary: Summary, conversation_id: str | None = None) -> Summary:
        """Async version of `add_summary`."""
        await self._aupdate(lambda c: c.summaries.append(summary), conversation_id)
        return summary

    def get_summaries(self, conversation_id: str | None = None) -> list[Summary]:
        """Return every summary, oldest first. Empty if the conversation does not exist."""
        data = self._read(self._resolve(conversation_id))
        return Conversation.from_dict(data).summaries if data else []

    async def aget_summaries(self, conversation_id: str | None = None) -> list[Summary]:
        """Async version of `get_summaries`."""
        data = await self._aread(self._resolve(conversation_id))
        return Conversation.from_dict(data).summaries if data else []

    def update_token_counts(self, conversation_id: str | None = None) -> None:
        """Recount all tokens, for example after changing `token_counter`.

        Raises:
            KeyError: If the conversation does not exist.
        """
        self._update(self._recount, conversation_id)

    async def aupdate_token_counts(self, conversation_id: str | None = None) -> None:
        """Async version of `update_token_counts`."""
        await self._aupdate(self._recount, conversation_id)

    # --- Helpers ---

    def _resolve(self, conversation_id: str | None) -> str:
        resolved_id = self.conversation_id if conversation_id is None else conversation_id
        if resolved_id is None:
            raise ValueError("Pass a conversation_id here or to the backend")
        return resolved_id

    def _new(self, conversation_id: str | None, user_id: str | None = None) -> Conversation:
        conversation = Conversation(user_id=self.user_id if user_id is None else user_id)
        resolved_id = self.conversation_id if conversation_id is None else conversation_id
        if resolved_id is not None:
            conversation.id = resolved_id
        return conversation

    def _check_list(self, user_id: str | None, limit: int, offset: int) -> str:
        resolved_id = self.user_id if user_id is None else user_id
        if resolved_id is None:
            raise ValueError("Pass a user_id here or to the backend")
        if limit < 1 or offset < 0:
            raise ValueError("limit must be at least 1 and offset must not be negative")
        return resolved_id

    def _loaded(self, conversation_id: str, data: dict[str, Any] | None, create: bool = False) -> Conversation:
        if data is not None:
            return Conversation.from_dict(data)
        if create:
            return self._new(conversation_id)
        raise KeyError(f"Conversation '{conversation_id}' not found")

    def _prepare(self, conversation: Conversation) -> dict[str, Any]:
        conversation.updated_at = datetime.now(UTC)
        self._counted(conversation.messages)
        for summary in conversation.summaries:
            if summary.token_count is None:
                summary.token_count = self.token_counter(summary.text)
        return {**conversation.to_dict(), "version": conversation.version + 1}

    def _saved(self, conversation: Conversation, is_saved: bool) -> Conversation:
        if not is_saved:
            raise ConflictError(f"Conversation '{conversation.id}' has changed since it was loaded")
        conversation.version += 1
        return conversation

    def _counted(self, messages: Sequence[Message]) -> list[Message]:
        for message in messages:
            if message.token_count is None:
                message.token_count = self.token_counter(message.countable_text)
        return list(messages)

    def _recount(self, conversation: Conversation) -> None:
        for message in conversation.messages:
            message.token_count = self.token_counter(message.countable_text)
        for summary in conversation.summaries:
            summary.token_count = self.token_counter(summary.text)

    def _update(
        self, change: Callable[[Conversation], None], conversation_id: str | None, create: bool = False
    ) -> Conversation:
        """Load, change and save a conversation, starting over if another writer got there first."""
        resolved_id = self._resolve(conversation_id)
        for attempt in range(1, MAX_WRITE_ATTEMPTS + 1):
            conversation = self._loaded(resolved_id, self._read(resolved_id), create)
            change(conversation)
            try:
                return self.save(conversation)
            except ConflictError:
                if attempt == MAX_WRITE_ATTEMPTS:
                    raise
                time.sleep(random.uniform(0, MAX_RETRY_DELAY_SECONDS))
        raise AssertionError("unreachable")

    async def _aupdate(
        self, change: Callable[[Conversation], None], conversation_id: str | None, create: bool = False
    ) -> Conversation:
        """Async version of `_update`."""
        resolved_id = self._resolve(conversation_id)
        for attempt in range(1, MAX_WRITE_ATTEMPTS + 1):
            conversation = self._loaded(resolved_id, await self._aread(resolved_id), create)
            change(conversation)
            try:
                return await self.asave(conversation)
            except ConflictError:
                if attempt == MAX_WRITE_ATTEMPTS:
                    raise
                await asyncio.sleep(random.uniform(0, MAX_RETRY_DELAY_SECONDS))
        raise AssertionError("unreachable")


__all__ = ["AbstractBackend", "ConflictError"]
