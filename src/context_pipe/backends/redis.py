"""Redis storage."""

import json
from typing import Any

import redis
import redis.asyncio as redis_async

from context_pipe.backends.base import AbstractBackend

# Stores the data only if the stored version is the expected one, in a single atomic step.
WRITE_SCRIPT = """
if (redis.call('HGET', KEYS[1], 'version') or '0') ~= ARGV[1] then return 0 end
redis.call('HSET', KEYS[1], 'version', ARGV[2], 'data', ARGV[3])
if ARGV[4] ~= '' then redis.call('EXPIRE', KEYS[1], ARGV[4]) end
return 1
"""


class RedisBackend(AbstractBackend):
    """Stores each conversation in a Redis hash. Needs the `redis` extra."""

    def __init__(
        self,
        client: redis.Redis | None = None,
        *,
        async_client: redis_async.Redis | None = None,
        prefix: str = "context-pipe:",
        ttl_seconds: int | None = None,
        conversation_id: str | None = None,
        **options: Any,
    ) -> None:
        """Set the Redis clients. Pass one, or both to use sync and async methods.

        Args:
            client: Client for the sync methods.
            async_client: Client for the async methods.
            prefix: Start of every key.
            ttl_seconds: Delete a conversation this long after its last change. None keeps it.
            conversation_id: Default conversation for all methods.
            **options: `compact_engine` and `token_counter`; see `AbstractBackend`.
        """
        if client is None and async_client is None:
            raise ValueError("Pass client, async_client or both")
        if ttl_seconds is not None and ttl_seconds < 1:
            raise ValueError("ttl_seconds must be at least 1")
        super().__init__(conversation_id, **options)
        self._sync_client = client
        self._async_client = async_client
        self.prefix = prefix
        self.ttl_seconds = ttl_seconds

    # The client types mix sync and async results, so these are untyped.
    @property
    def _sync(self) -> Any:
        if self._sync_client is None:
            raise RuntimeError("Sync methods need `client`")
        return self._sync_client

    @property
    def _async(self) -> Any:
        if self._async_client is None:
            raise RuntimeError("Async methods need `async_client`")
        return self._async_client

    def _key(self, conversation_id: str) -> str:
        return f"{self.prefix}conversation:{conversation_id}"

    def _write_args(self, data: dict[str, Any], expected_version: int) -> tuple[Any, ...]:
        ttl = "" if self.ttl_seconds is None else self.ttl_seconds
        return (WRITE_SCRIPT, 1, self._key(data["id"]), expected_version, data["version"], json.dumps(data), ttl)

    def _read(self, conversation_id: str) -> dict[str, Any] | None:
        stored = self._sync.hget(self._key(conversation_id), "data")
        return None if stored is None else json.loads(stored)

    def _write(self, data: dict[str, Any], expected_version: int) -> bool:
        return bool(self._sync.eval(*self._write_args(data, expected_version)))

    def _delete(self, conversation_id: str) -> None:
        self._sync.delete(self._key(conversation_id))

    async def _aread(self, conversation_id: str) -> dict[str, Any] | None:
        stored = await self._async.hget(self._key(conversation_id), "data")
        return None if stored is None else json.loads(stored)

    async def _awrite(self, data: dict[str, Any], expected_version: int) -> bool:
        return bool(await self._async.eval(*self._write_args(data, expected_version)))

    async def _adelete(self, conversation_id: str) -> None:
        await self._async.delete(self._key(conversation_id))


__all__ = ["RedisBackend"]
