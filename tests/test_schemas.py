from context_pipe import Conversation, Message, Role, Summary, estimate_tokens


def test_estimate_tokens():
    assert [estimate_tokens(text) for text in ("", "a", "four", "fives")] == [0, 1, 1, 2]


def test_text_and_tokens_of_content_blocks():
    message = Message(Role.USER, [{"type": "text", "text": "four"}, {"type": "image_url", "image_url": {}}])
    assert message.text == "four"
    assert message.tokens == 1


def test_to_messages():
    conversation = Conversation(
        messages=[
            Message(Role.USER, "old", is_summarized=True),
            Message(Role.ASSISTANT, "", tool_calls=[{"id": "1", "name": "add", "args": {"x": 1}}]),
            Message(Role.TOOL, "2", tool_call_id="1"),
            Message(Role.SYSTEM, "be brief"),
        ],
        summaries=[Summary("ignored"), Summary("latest")],
    )
    assert conversation.to_messages() == [
        {"role": "system", "content": "be brief"},
        {"role": "user", "content": "Summary of the conversation so far:\nlatest"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"id": "1", "type": "function", "function": {"name": "add", "arguments": '{"x": 1}'}}],
        },
        {"role": "tool", "content": "2", "tool_call_id": "1"},
    ]


def test_to_messages_with_limit():
    conversation = Conversation(
        messages=[
            Message(Role.SYSTEM, "sys", token_count=5),
            Message(Role.USER, "one", token_count=10),
            Message(Role.ASSISTANT, "", token_count=10, tool_calls=[{"id": "1", "name": "f", "args": {}}]),
            Message(Role.TOOL, "result", token_count=10, tool_call_id="1"),
            Message(Role.USER, "two", token_count=10),
        ]
    )

    def roles(limit):
        return [m["role"] for m in conversation.to_messages(max_tokens=limit)]

    assert roles(45) == ["system", "user", "assistant", "tool", "user"]
    assert roles(35) == ["system", "assistant", "tool", "user"]
    assert roles(25) == ["system", "user"]
    assert roles(0) == ["system"]
