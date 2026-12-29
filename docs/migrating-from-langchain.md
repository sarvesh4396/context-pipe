# Migrating from LangChain

context-pipe can replace LangChain's chat history, summarization and trimming. It does not replace its models, chains or agents.

LangChain has deprecated `BaseChatMessageHistory` and `InMemoryChatMessageHistory` and plans to remove them in 2.0.

| LangChain | context-pipe |
|---|---|
| `InMemoryChatMessageHistory` | `MemoryBackend` |
| Redis and SQL chat histories | `RedisBackend`, `SQLAlchemyBackend` |
| `SummarizationMiddleware` | `CompactionEngine` with a `CompactionPolicy` |
| `trim_messages` | `Conversation.to_messages(max_tokens=...)` |

## Chat history

Before:

```py
from langchain_core.chat_history import InMemoryChatMessageHistory

history = InMemoryChatMessageHistory()
history.add_user_message("Hi")
history.add_ai_message("Hello!")
history.messages
```

After:

```python
from context_pipe import MemoryBackend

history = MemoryBackend("session-1")
history.add_user_message("Hi")
history.add_ai_message("Hello!")
history.messages
```

`add_message`, `add_messages`, `aadd_messages`, `aget_messages`, `clear` and `aclear` keep their names. The messages are context-pipe `Message` objects, so convert LangChain ones as shown [below](#keep-using-langchain-models).

## Summarization

Before:

```py
from langchain.agents import create_agent
from langchain.agents.middleware import SummarizationMiddleware

agent = create_agent(
    model=model,
    middleware=[
        SummarizationMiddleware(model=model, trigger=("tokens", 4000), keep=("messages", 20)),
    ],
)
```

After:

```python
from context_pipe import CompactionEngine, CompactionPolicy


def summarize(messages):
    return "..."  # call your LLM here


engine = CompactionEngine(CompactionPolicy(trigger=("tokens", 4000), keep=("messages", 20)), summarize)
history = MemoryBackend("session-1", compact_engine=engine)
```

Some things work differently:

- `("fraction", 0.8)` is not supported. Work out the number of tokens for your model.
- A list of triggers means "any of these". Triggers that must all be met are not supported.
- If the summary fails, LangChain raises the error. context-pipe logs it, keeps the messages and tries again later.
- By default, summarized messages stay in storage. Use `WipeMode.WIPE` to delete them.

## Trimming

Before:

```py
from langchain_core.messages import trim_messages

trim_messages(messages, max_tokens=2000, token_counter="approximate", include_system=True)
```

After:

```python
history.add_user_message("Hi")
history.load().to_messages(max_tokens=2000)
```

## Keep using LangChain models

You can switch the history first and keep your LangChain models. Install the converters with `pip install "context-pipe[langchain]"`.

```python
from langchain_core.messages import AIMessage, HumanMessage

from context_pipe.integrations.langchain import from_langchain, to_langchain

history = MemoryBackend("session-2")
history.add_messages(from_langchain([HumanMessage("Hi"), AIMessage("Hello!")]))

to_langchain(history.messages)  # pass these to a LangChain model
```

This returns every stored message. If you also use compaction, convert only the active ones and add the summary yourself:

```python
from langchain_core.messages import SystemMessage

conversation = history.load()
messages = to_langchain(conversation.active_messages)
if conversation.latest_summary:
    messages.insert(0, SystemMessage(f"Conversation so far: {conversation.latest_summary.text}"))
```

Tool calls, content blocks, names and usage data survive the conversion both ways. A tool message's `artifact` is dropped.

## Move stored conversations

Read each session with your existing LangChain history class, then write it to the new backend:

```py
for session_id in session_ids:
    old = make_langchain_history(session_id)
    history.add_messages(from_langchain(old.messages), session_id)
```

Run this without a `compact_engine`, or long sessions will be summarized as they are copied. Each run appends, so clear a session before copying it again.
