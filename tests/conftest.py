"""Runs the backend tests on every backend, through both the sync and async methods."""

import asyncio
import os
from uuid import uuid4

import pytest
import redis
import redis.asyncio as redis_async
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import create_async_engine

from context_pipe import MemoryBackend
from context_pipe.backends.redis import RedisBackend
from context_pipe.backends.sqlalchemy import SQLAlchemyBackend


class Store:
    """Calls a backend method by its sync name, in sync or async mode."""

    def __init__(self, backend, is_async):
        self.backend = backend
        self.is_async = is_async

    async def call(self, name, *args, **kwargs):
        if self.is_async:
            return await getattr(self.backend, f"a{name}")(*args, **kwargs)
        return await asyncio.to_thread(getattr(self.backend, name), *args, **kwargs)


def _require_env(name):
    url = os.environ.get(name)
    if not url:
        pytest.skip(f"{name} is not set")
    return url


@pytest.fixture(params=["sync", "async"])
def is_async(request):
    return request.param == "async"


@pytest.fixture(params=["memory", "redis", "sqlite", "postgres"])
async def store(request, tmp_path, is_async):
    conversation_id = uuid4().hex
    if request.param == "memory":
        yield Store(MemoryBackend(conversation_id), is_async)
    elif request.param == "redis":
        url = _require_env("REDIS_URL")
        client, async_client = redis.Redis.from_url(url), redis_async.Redis.from_url(url)
        backend = RedisBackend(client, async_client=async_client, prefix="test:", conversation_id=conversation_id)
        yield Store(backend, is_async)
        backend.delete()
        client.close()
        await async_client.aclose()
    else:
        if request.param == "sqlite":
            url = f"sqlite:///{tmp_path}/test.db"
            async_url = url.replace("sqlite:", "sqlite+aiosqlite:")
        else:
            url = async_url = _require_env("DATABASE_URL")
        engine, async_engine = create_engine(url), create_async_engine(async_url)
        backend = SQLAlchemyBackend(engine, async_engine=async_engine, conversation_id=conversation_id)
        await Store(backend, is_async).call("create_tables")
        yield Store(backend, is_async)
        backend.delete()
        engine.dispose()
        await async_engine.dispose()
