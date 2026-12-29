# Changelog

This project follows [Semantic Versioning](https://semver.org).

## 0.2.0

The first usable release. The storage packages that 0.1.0 depended on were never published, so its `memory`, `redis`, `sqlalchemy` and `all` extras could not be installed.

### Breaking changes

- `CompactionPolicy` replaces `WindowPolicy`. It takes `trigger` and `keep`, such as `("tokens", 4000)` or `("messages", 20)`.
- `CompactionEngine` has `compact` and `acompact` in place of `maybe_compact`.
- Backends are part of this package. `MemoryBackend` is included, and the others need the `redis` or `sqlalchemy` extra.
- IDs of conversations, messages and summaries are strings.
- Summaries point to the first and last message they cover by ID, not by position.

### Added

- Working memory, Redis and SQLAlchemy backends, sync and async, that are safe with several writers.
- `list_conversations`, which lists a user's conversations by last update.
- `Conversation.to_messages`, which builds the message list for an LLM call and can trim it to a token limit.
- Tool calls, tool results and content blocks.
- Any function can be a compactor. `OpenAICompactor` and `SimpleCompactor` are included.
- `token_counter`, with a built-in estimate as the default.
- LangChain message converters in the `langchain` extra, and a migration guide.

### Fixed

- Messages are summarized once, not on every check.
- System messages are never summarized, and tool calls stay with their results.
- A failed or empty summary no longer risks losing messages.

## 0.1.0

- First release.
