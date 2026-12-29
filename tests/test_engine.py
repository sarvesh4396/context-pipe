import asyncio

import pytest

from context_pipe import CompactionEngine, CompactionPolicy, Conversation, Message, OpenAICompactor, Role, WipeMode


def users(count, tokens=10):
    return [Message(Role.USER, str(n), token_count=tokens) for n in range(count)]


def call(*ids):
    return Message(Role.ASSISTANT, "", tool_calls=[{"id": i, "name": "f", "args": {}} for i in ids])


def result(call_id):
    return Message(Role.TOOL, "ok", tool_call_id=call_id)


class Recorder:
    """A summarizer function that remembers what it was given."""

    def __init__(self, reply="summary"):
        self.reply = reply
        self.calls = []

    def __call__(self, messages):
        self.calls.append([m.text for m in messages])
        return self.reply


def compact(messages, summarizer=None, **policy):
    conversation = Conversation(messages=messages)
    engine = CompactionEngine(CompactionPolicy(**policy), summarizer or Recorder())
    return engine.compact(conversation), conversation


def test_below_trigger_does_nothing():
    is_compacted, conversation = compact(users(3), trigger=("tokens", 31), keep=("messages", 1))
    assert not is_compacted
    assert conversation.summaries == []


def test_any_trigger_is_enough():
    is_compacted, _ = compact(users(3), trigger=[("tokens", 999), ("messages", 3)], keep=("messages", 1))
    assert is_compacted


@pytest.mark.parametrize(
    ("keep", "expected"),
    [(("messages", 1), ["3"]), (("messages", 0), []), (("tokens", 25), ["2", "3"]), (("tokens", 0), [])],
)
def test_keep(keep, expected):
    _, conversation = compact(users(4), trigger=("tokens", 40), keep=keep)
    assert [m.content for m in conversation.active_messages] == expected


def test_messages_are_summarized_once_and_summaries_build_on_each_other():
    recorder = Recorder()
    conversation = Conversation(messages=users(4))
    engine = CompactionEngine(CompactionPolicy(trigger=("messages", 4), keep=("messages", 2)), recorder)
    assert engine.compact(conversation)
    assert not engine.compact(conversation)

    conversation.messages += [Message(Role.USER, "4"), Message(Role.USER, "5")]
    assert engine.compact(conversation)
    assert recorder.calls == [["0", "1"], ["Summary of the conversation so far:\nsummary", "2", "3"]]
    assert conversation.summaries[0].last_message_id == conversation.messages[1].id


def test_instructions_are_never_summarized():
    messages = [Message(Role.SYSTEM, "sys"), *users(3), Message(Role.DEVELOPER, "dev")]
    _, conversation = compact(messages, trigger=("messages", 3), keep=("messages", 0), wipe_mode=WipeMode.WIPE)
    assert [m.content for m in conversation.messages] == ["sys", "dev"]


def test_tool_results_stay_with_their_call():
    messages = [*users(2), call("a", "b"), result("a"), result("b")]
    _, conversation = compact(messages, trigger=("messages", 5), keep=("messages", 1))
    assert conversation.active_messages == messages[2:]


def test_open_tool_calls_are_not_summarized():
    messages = [*users(2), call("a", "b"), result("a")]
    _, conversation = compact(messages, trigger=("messages", 4), keep=("messages", 0))
    assert conversation.active_messages == messages[2:]

    messages = [*users(2), call("a"), result("a")]
    _, conversation = compact(messages, trigger=("messages", 4), keep=("messages", 0))
    assert conversation.active_messages == []


def test_empty_summary_changes_nothing():
    conversation = Conversation(messages=users(3))
    policy = CompactionPolicy(trigger=("messages", 3), keep=("messages", 0), wipe_mode=WipeMode.WIPE)
    with pytest.raises(ValueError):
        CompactionEngine(policy, Recorder(" ")).compact(conversation)
    assert len(conversation.active_messages) == 3


def test_async_function():
    async def summarize(messages):
        return "async summary"

    engine = CompactionEngine(CompactionPolicy(trigger=("messages", 2), keep=("messages", 0)), summarize)
    conversation = Conversation(messages=users(2))
    with pytest.raises(TypeError):
        engine.compact(conversation)
    assert asyncio.run(engine.acompact(conversation))
    assert conversation.latest_summary.text == "async summary"


@pytest.mark.parametrize(
    "policy",
    [
        {"trigger": []},
        {"trigger": ("words", 5)},
        {"keep": ("tokens", -1)},
        {"trigger": ("messages", 5), "keep": ("messages", 5)},
    ],
)
def test_invalid_policy(policy):
    with pytest.raises(ValueError):
        CompactionPolicy(**policy)


def test_openai_request(monkeypatch):
    compactor = OpenAICompactor("some-model", api_key="test")
    requests = []

    class Reply:
        choices = [type("Choice", (), {"message": type("Text", (), {"content": "done"})})]

    monkeypatch.setattr(compactor.client.chat.completions, "create", lambda **kw: requests.append(kw) or Reply)
    assert compactor.summarize([Message(Role.USER, "hi"), call("a")]) == "done"
    assert requests[0]["model"] == "some-model"
    assert requests[0]["messages"][1]["content"].startswith("USER: hi\nASSISTANT: [tool calls:")
