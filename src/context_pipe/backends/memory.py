"""In-process storage."""

from copy import deepcopy
from threading import Lock
from typing import Any

from context_pipe.backends.base import AbstractBackend


class MemoryBackend(AbstractBackend):
    """Keeps conversations in memory. Each instance has its own, lost when the process ends."""

    def __init__(self, conversation_id: str | None = None, **options: Any) -> None:
        """Create an empty store. Takes the same options as `AbstractBackend`."""
        super().__init__(conversation_id, **options)
        self._conversations: dict[str, dict[str, Any]] = {}
        self._lock = Lock()

    def _read(self, conversation_id: str) -> dict[str, Any] | None:
        with self._lock:
            return deepcopy(self._conversations.get(conversation_id))

    def _write(self, data: dict[str, Any], expected_version: int) -> bool:
        with self._lock:
            stored = self._conversations.get(data["id"])
            if (stored["version"] if stored else 0) != expected_version:
                return False
            self._conversations[data["id"]] = data
            return True

    def _delete(self, conversation_id: str) -> None:
        with self._lock:
            self._conversations.pop(conversation_id, None)

    async def _aread(self, conversation_id: str) -> dict[str, Any] | None:
        return self._read(conversation_id)

    async def _awrite(self, data: dict[str, Any], expected_version: int) -> bool:
        return self._write(data, expected_version)

    async def _adelete(self, conversation_id: str) -> None:
        self._delete(conversation_id)


__all__ = ["MemoryBackend"]
