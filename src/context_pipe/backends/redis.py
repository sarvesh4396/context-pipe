"""Redis storage."""

import json
from datetime import datetime
from typing import Any

import redis
import redis.asyncio as redis_async

from context_pipe.backends.base import AbstractBackend
from context_pipe.schemas import ConversationInfo

# Stores the data only if the stored version is the expected one, in a single atomic step.
WRITE_SCRIPT = """
if (redis.call('HGET', KEYS[1], 'version') or '0') ~= ARGV[1] then return 0 end
redis.call('HSET', KEYS[1], 'version', ARGV[2], 'data', ARGV[3], 'info', ARGV[4])
if ARGV[5] ~= '' then redis.call('EXPIRE', KEYS[1], ARGV[5]) end
return 1
"""


class RedisBackend(AbstractBackend):
    """Stores each conversation in a Redis hash. Needs the `redis` extra.

    Each user also has a sorted set of conversation IDs, used for listing. It is updated
    just after the conversation, because Redis Cluster cannot change both in one step. If
    that second step is lost, the next save repairs it.
    """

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
            **options: `user_id`, `compact_engine` and `token_counter`; see `AbstractBackend`.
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
        info = json.dumps({key: data[key] for key in ("user_id", "created_at", "updated_at")})
        key = self._key(data["id"])
        return (WRITE_SCRIPT, 1, key, expected_version, data["version"], json.dumps(data), info, ttl)

    def _user_key(self, user_id: str) -> str:
        return f"{self.prefix}user:{user_id}"

    def _queue_index_update(self, pipeline: Any, data: dict[str, Any]) -> None:
        key = self._user_key(data["user_id"])
        # `gt` keeps the latest time if two writers get here out of order.
        pipeline.zadd(key, {data["id"]: datetime.fromisoformat(data["updated_at"]).timestamp()}, gt=True)
        if self.ttl_seconds is None:
            pipeline.persist(key)
        else:
            pipeline.expire(key, self.ttl_seconds)

    @staticmethod
    def _parse_page(
        user_id: str, ids: list[bytes | str], stored: list[bytes | str | None]
    ) -> tuple[list[ConversationInfo], list[bytes | str]]:
        """Split a page into conversations and IDs that no longer belong in the user's list."""
        infos, stale = [], []
        for raw_id, raw_info in zip(ids, stored, strict=True):
            info = json.loads(raw_info) if raw_info else {}
            if info.get("user_id") != user_id:
                stale.append(raw_id)
                continue
            infos.append(
                ConversationInfo(
                    id=raw_id.decode() if isinstance(raw_id, bytes) else raw_id,
                    user_id=user_id,
                    created_at=datetime.fromisoformat(info["created_at"]),
                    updated_at=datetime.fromisoformat(info["updated_at"]),
                )
            )
        return infos, stale

    def _queue_infos(self, pipeline: Any, ids: list[bytes | str]) -> None:
        for raw_id in ids:
            pipeline.hget(self._key(raw_id.decode() if isinstance(raw_id, bytes) else raw_id), "info")

    def _read(self, conversation_id: str) -> dict[str, Any] | None:
        stored = self._sync.hget(self._key(conversation_id), "data")
        return None if stored is None else json.loads(stored)

    def _write(self, data: dict[str, Any], expected_version: int) -> bool:
        if not self._sync.eval(*self._write_args(data, expected_version)):
            return False
        if data["user_id"] is not None:
            pipeline = self._sync.pipeline(transaction=False)
            self._queue_index_update(pipeline, data)
            pipeline.execute()
        return True

    def _delete(self, conversation_id: str) -> None:
        key = self._key(conversation_id)
        info = self._sync.hget(key, "info")
        self._sync.delete(key)
        if info and (user_id := json.loads(info)["user_id"]) is not None:
            self._sync.zrem(self._user_key(user_id), conversation_id)

    def _list(self, user_id: str, limit: int, offset: int) -> list[ConversationInfo]:
        key = self._user_key(user_id)
        while True:
            ids = self._sync.zrevrange(key, offset, offset + limit - 1)
            pipeline = self._sync.pipeline(transaction=False)
            self._queue_infos(pipeline, ids)
            infos, stale = self._parse_page(user_id, ids, pipeline.execute())
            if not stale:
                return infos
            # Expired conversations leave their ID behind. Remove them and read the page again.
            self._sync.zrem(key, *stale)

    async def _aread(self, conversation_id: str) -> dict[str, Any] | None:
        stored = await self._async.hget(self._key(conversation_id), "data")
        return None if stored is None else json.loads(stored)

    async def _awrite(self, data: dict[str, Any], expected_version: int) -> bool:
        if not await self._async.eval(*self._write_args(data, expected_version)):
            return False
        if data["user_id"] is not None:
            pipeline = self._async.pipeline(transaction=False)
            self._queue_index_update(pipeline, data)
            await pipeline.execute()
        return True

    async def _adelete(self, conversation_id: str) -> None:
        key = self._key(conversation_id)
        info = await self._async.hget(key, "info")
        await self._async.delete(key)
        if info and (user_id := json.loads(info)["user_id"]) is not None:
            await self._async.zrem(self._user_key(user_id), conversation_id)

    async def _alist(self, user_id: str, limit: int, offset: int) -> list[ConversationInfo]:
        key = self._user_key(user_id)
        while True:
            ids = await self._async.zrevrange(key, offset, offset + limit - 1)
            pipeline = self._async.pipeline(transaction=False)
            self._queue_infos(pipeline, ids)
            infos, stale = self._parse_page(user_id, ids, await pipeline.execute())
            if not stale:
                return infos
            await self._async.zrem(key, *stale)


__all__ = ["RedisBackend"]
