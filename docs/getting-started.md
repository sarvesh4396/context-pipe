# Getting started

## Store a conversation

```python
from context_pipe import MemoryBackend

history = MemoryBackend("user-42")
history.add_user_message("What is Python?")
history.add_ai_message("A programming language.")

history.load().to_messages()
```

The first message creates the conversation. To use one backend for many conversations, pass the ID to each call instead:

```python
history = MemoryBackend()
history.add_user_message("Hello", "user-1")
history.add_user_message("Hi", "user-2")
```

For other roles, tool calls or metadata, add a `Message`:

```python
from context_pipe import Message, Role

history = MemoryBackend("user-42")
history.add_messages(
    [
        Message(Role.SYSTEM, "You are a weather assistant."),
        Message(Role.USER, "Weather in Paris?", metadata={"source": "web"}),
        Message(
            Role.ASSISTANT,
            "",
            tool_calls=[{"id": "call_1", "name": "get_weather", "args": {"city": "Paris"}}],
        ),
        Message(Role.TOOL, "18°C", tool_call_id="call_1"),
    ]
)
```

## List a user's conversations

Give a conversation an owner when you create it, then list that owner's conversations, most recently updated first:

```python
history = MemoryBackend()
history.create("chat-1", user_id="user-42")
history.create("chat-2", user_id="user-42")

for info in history.list_conversations("user-42", limit=20, offset=0):
    print(info.id, info.updated_at)
```

If a backend serves one user, pass `user_id` to the backend instead. It then owns every conversation the backend creates, including those created by a first message.

- The list does not include messages. Use `load` to get them.
- `user_id` is not access control. `load` returns any conversation whose ID you give it, so check that it belongs to the user first: `history.load(chat_id).user_id`.
- Do not change the owner after creation.

## Summarize long conversations

```python
from context_pipe import CompactionEngine, CompactionPolicy


def summarize(messages: list[Message]) -> str:
    return "..."  # call your LLM here


engine = CompactionEngine(
    CompactionPolicy(trigger=("tokens", 4000), keep=("messages", 20)),
    summarize,
)
history = MemoryBackend("user-42", compact_engine=engine)
```

Summaries are written while a message is being added, so that call takes as long as your LLM does. An async function works too, but only with the async methods. See [how compaction works](compaction.md) for the details.

## Choose a backend

Pass a sync client, an async client, or both. Calling a method without the matching client raises an error.

### Redis

```bash
pip install "context-pipe[redis]"
```

```py
import redis.asyncio
from context_pipe.backends.redis import RedisBackend

history = RedisBackend(
    async_client=redis.asyncio.Redis.from_url("redis://localhost"),
    ttl_seconds=7 * 24 * 3600,  # optional: delete a week after the last change
    conversation_id="user-42",
)
await history.aadd_user_message("Hello")
```

### SQL databases

Install a driver for your database as well, such as `psycopg` for PostgreSQL.

```bash
pip install "context-pipe[sqlalchemy]"
```

```python
from sqlalchemy import create_engine

from context_pipe.backends.sqlalchemy import SQLAlchemyBackend

history = SQLAlchemyBackend(create_engine("sqlite://"), conversation_id="user-42")
history.create_tables()  # once; or add this module's `metadata` to your migrations
history.add_user_message("Hello")
```

Each conversation is one row, rewritten on every change. That suits normal chats, but not conversations with many thousands of messages.

### Your own

Subclass `AbstractBackend` and implement `_read`, `_write`, `_delete` and `_list`, plus `_aread`, `_awrite`, `_adelete` and `_alist`. Everything else is built on those.

## Count tokens exactly

By default, tokens are estimated at four characters each. For exact counts, pass your model's tokenizer:

```py
import tiktoken

encoding = tiktoken.get_encoding("o200k_base")
history = MemoryBackend("user-42", token_counter=lambda text: len(encoding.encode(text)))
```

Images and other non-text content count as zero. Set `token_count` on those messages yourself.

## Handle conflicts

Adding messages is safe from several processes at once. If you load a conversation, change it and `save` it, you get a `ConflictError` when someone else has changed it in the meantime. Load it again and reapply your change.
