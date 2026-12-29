import asyncio

import pytest
import redis

from context_pipe import (
    CompactionEngine,
    CompactionPolicy,
    ConflictError,
    Conversation,
    MemoryBackend,
    Message,
    Role,
    SimpleCompactor,
    Summary,
    WipeMode,
)
from context_pipe.backends.redis import RedisBackend
from context_pipe.backends.sqlalchemy import SQLAlchemyBackend

CONCURRENT_WRITERS = 10


async def test_round_trip_keeps_every_field(store):
    conversation = Conversation(
        id=store.backend.conversation_id,
        messages=[
            Message(Role.USER, [{"type": "text", "text": "héllo"}], metadata={"a": [1]}, is_summarized=True),
            Message(Role.ASSISTANT, "", tool_calls=[{"id": "1", "name": "f", "args": {"x": 1}}]),
            Message(Role.TOOL, "result", tool_call_id="1", token_count=7),
        ],
        summaries=[Summary("text", "first", "last")],
    )
    await store.call("save", conversation)
    assert await store.call("load") == conversation
    assert conversation.version == 1
    assert conversation.messages[2].token_count == 7


async def test_lifecycle(store):
    assert not await store.call("exists")
    with pytest.raises(KeyError):
        await store.call("load")
    assert await store.call("get_messages") == []

    await store.call("create")
    assert await store.call("exists")
    with pytest.raises(ConflictError):
        await store.call("create")

    await store.call("clear")
    assert not await store.call("exists")
    await store.call("delete")


async def test_adding_messages_creates_the_conversation(store):
    await store.call("add_user_message", "hi")
    await store.call("add_ai_message", "hello")
    await store.call("add_messages", [Message(Role.USER, "a"), Message(Role.USER, "b")])
    messages = await store.call("get_messages")
    assert [m.content for m in messages] == ["hi", "hello", "a", "b"]
    assert messages == await asyncio.to_thread(lambda: store.backend.messages)


async def test_stale_save_is_rejected(store):
    await store.call("create")
    stale = await store.call("load")
    await store.call("add_user_message", "new")
    with pytest.raises(ConflictError):
        await store.call("save", stale)
    assert len(await store.call("get_messages")) == 1


async def test_concurrent_writers_lose_nothing(store):
    await asyncio.gather(*(store.call("add_user_message", str(n)) for n in range(CONCURRENT_WRITERS)))
    contents = sorted(m.content for m in await store.call("get_messages"))
    assert contents == [str(n) for n in range(CONCURRENT_WRITERS)]


async def test_summaries_and_token_counts(store):
    with pytest.raises(KeyError):
        await store.call("add_summary", Summary("x"))
    await store.call("add_user_message", "four")
    await store.call("add_summary", Summary("x"))
    assert [s.text for s in await store.call("get_summaries")] == ["x"]

    store.backend.token_counter = len
    await store.call("update_token_counts")
    assert (await store.call("load")).total_tokens == len("four") + len("x")


@pytest.mark.parametrize("wipe_mode", WipeMode)
async def test_adding_messages_compacts(store, wipe_mode):
    policy = CompactionPolicy(trigger=("messages", 4), keep=("messages", 2), wipe_mode=wipe_mode)
    store.backend.compact_engine = CompactionEngine(policy, SimpleCompactor())
    for n in range(5):
        await store.call("add_user_message", str(n))

    conversation = await store.call("load")
    assert [m.content for m in conversation.active_messages] == ["2", "3", "4"]
    assert len(conversation.messages) == (5 if wipe_mode is WipeMode.KEEP else 3)
    assert len(conversation.summaries) == 1


async def test_failing_compactor_keeps_the_messages(store, caplog):
    def fail(messages):
        raise RuntimeError("model is down")

    policy = CompactionPolicy(trigger=("messages", 2), keep=("messages", 0), wipe_mode=WipeMode.WIPE)
    store.backend.compact_engine = CompactionEngine(policy, fail)
    for n in range(3):
        await store.call("add_user_message", str(n))
    assert len(await store.call("get_messages")) == 3
    assert "model is down" in caplog.text


def test_loaded_conversations_are_copies():
    backend = MemoryBackend("c")
    backend.add_message(Message(Role.USER, "hi", metadata={"tags": []}))
    backend.load().messages[0].metadata["tags"].append("changed")
    assert backend.messages[0].metadata == {"tags": []}
    assert MemoryBackend("c").messages == []


def test_missing_configuration():
    with pytest.raises(ValueError):
        MemoryBackend().load()
    with pytest.raises(ValueError):
        RedisBackend()
    with pytest.raises(ValueError):
        SQLAlchemyBackend()
    with pytest.raises(RuntimeError, match="async_client"):
        asyncio.run(RedisBackend(redis.Redis()).aload("c"))


async def test_redis_ttl(store):
    if not isinstance(store.backend, RedisBackend):
        pytest.skip("Redis only")
    store.backend.ttl_seconds = 60
    await store.call("create")
    key = store.backend._key(store.backend.conversation_id)
    assert 0 < store.backend._sync.ttl(key) <= 60
