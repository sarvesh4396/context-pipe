# context-pipe

[![PyPI](https://img.shields.io/pypi/v/context-pipe.svg)](https://pypi.org/project/context-pipe/)
[![Python](https://img.shields.io/pypi/pyversions/context-pipe.svg)](https://pypi.org/project/context-pipe/)
[![CI](https://github.com/sarvesh4396/context-pipe/actions/workflows/ci.yml/badge.svg)](https://github.com/sarvesh4396/context-pipe/actions/workflows/ci.yml)

Conversation history for LLM applications. context-pipe stores messages, summarizes older ones when the conversation gets too long, and gives you the message list for your next LLM call.

It works with any LLM and any framework, and the core has no dependencies.

```bash
pip install context-pipe
```

Requires Python 3.11 or newer.

## Quick start

```python
from context_pipe import CompactionEngine, CompactionPolicy, MemoryBackend, SimpleCompactor

engine = CompactionEngine(
    CompactionPolicy(trigger=("tokens", 4000), keep=("messages", 20)),
    SimpleCompactor(),  # swap in an LLM for real use, see below
)
history = MemoryBackend("user-42", compact_engine=engine)

history.add_user_message("What is the capital of France?")
history.add_ai_message("Paris.")

messages = history.load().to_messages()
# [{'role': 'user', 'content': 'What is the capital of France?'},
#  {'role': 'assistant', 'content': 'Paris.'}]
```

Pass `messages` to any client that accepts the OpenAI chat format. Once the conversation reaches 4,000 tokens, everything except the last 20 messages is replaced by a summary.

## Summarize with an LLM

The compactor can be any function that takes messages and returns text, sync or async:

```python
from context_pipe import CompactionEngine, CompactionPolicy, Message


async def summarize(messages: list[Message]) -> str:
    transcript = "\n".join(f"{m.role.value}: {m.text}" for m in messages)
    return await my_llm(f"Summarize this conversation:\n{transcript}")


engine = CompactionEngine(CompactionPolicy(), summarize)
```

Or use the built-in one for OpenAI models, `OpenAICompactor("model-name")`, from `pip install "context-pipe[openai]"`.

## Storage

| Backend | Install | Use it for |
|---|---|---|
| `MemoryBackend` | included | Tests and single-process apps |
| `RedisBackend` | `context-pipe[redis]` | Shared, fast, optional expiry |
| `SQLAlchemyBackend` | `context-pipe[sqlalchemy]` plus your database driver | PostgreSQL, SQLite and others |

All of them have the same methods, and an async version of each with an `a` prefix, such as `aadd_message`. If two processes write to one conversation at the same time, neither message is lost.

## Documentation

- [Getting started](https://sarvesh4396.github.io/context-pipe/getting-started/)
- [How compaction works](https://sarvesh4396.github.io/context-pipe/compaction/)
- [Migrating from LangChain](https://sarvesh4396.github.io/context-pipe/migrating-from-langchain/)

## Development

You need [uv](https://docs.astral.sh/uv/) and Docker.

```bash
uv sync --all-extras
make lint
make test   # starts Redis and PostgreSQL; `uv run pytest` alone skips their tests
make down   # stops them and deletes their data
```

## License

MIT
