# context-pipe

Conversation history for LLM applications. context-pipe stores messages, summarizes older ones when the conversation gets too long, and gives you the message list for your next LLM call.

It works with any LLM and any framework, and the core has no dependencies.

```bash
pip install context-pipe
```

## How it fits together

| Part | Job |
|---|---|
| **Backend** | Stores conversations: memory, Redis or SQL |
| **Policy** | Says when to summarize and how much to leave alone |
| **Compactor** | Writes the summary, usually by calling an LLM |
| **Engine** | Applies the policy and the compactor |

You add messages to a backend. It stores them, then asks the engine whether the conversation is too long. When you call your LLM, `to_messages()` returns your system messages, the latest summary and the recent messages.

## Next steps

- [Getting started](getting-started.md)
- [How compaction works](compaction.md)
- [Migrating from LangChain](migrating-from-langchain.md)
