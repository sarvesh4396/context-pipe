# How compaction works

Compaction replaces older messages with a summary, so the conversation fits in the model's context window.

## The policy

```python
from context_pipe import CompactionPolicy, WipeMode

CompactionPolicy(
    trigger=[("tokens", 8000), ("messages", 100)],  # whichever comes first
    keep=("tokens", 2000),
    wipe_mode=WipeMode.KEEP,
)
```

- **`trigger`** is the size at which compaction starts. It counts the latest summary and every message that has not been summarized.
- **`keep`** is how much of the latest history stays as it is.
- **`wipe_mode`** decides what happens to summarized messages. `KEEP`, the default, leaves them in storage but out of LLM calls. `WIPE` deletes them.

Leave a good gap between `trigger` and `keep`. The LLM is called each time the conversation grows from one to the other, so a small gap means many calls.

## What is guaranteed

- System and developer messages are never summarized.
- A tool call and its results stay together, and a call still waiting for results is left alone.
- Each summary includes the previous one, so only the latest is sent to the LLM.
- Messages are stored before the summary is written. If your compactor fails or returns nothing, no message is lost: the error is logged, and compaction is tried again when the next message is added.

## Trim without summarizing

To fit a limit without calling an LLM, drop the oldest messages from the request. Storage is not changed.

```python
from context_pipe import MemoryBackend

history = MemoryBackend("user-42")
history.add_user_message("Hello")

history.load().to_messages(max_tokens=2000)
```

System messages and the summary are always included, even if they are over the limit on their own.

## Run it yourself

You can use the engine without a backend. It changes the conversation in place.

```python
from context_pipe import CompactionEngine, Conversation, Message, Role, SimpleCompactor

engine = CompactionEngine(CompactionPolicy(trigger=("messages", 3), keep=("messages", 1)), SimpleCompactor())
conversation = Conversation(messages=[Message(Role.USER, text) for text in ("one", "two", "three")])

assert engine.compact(conversation)
assert len(conversation.active_messages) == 1
```
