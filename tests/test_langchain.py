import pytest
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, RemoveMessage, SystemMessage, ToolMessage

from context_pipe import MemoryBackend, Role
from context_pipe.integrations.langchain import from_langchain, to_langchain


def test_round_trip_through_storage():
    messages = [
        SystemMessage("be brief", id="0"),
        SystemMessage("dev", id="1", additional_kwargs={"__openai_role__": "developer"}),
        HumanMessage([{"type": "text", "text": "hi"}], id="2", name="sam"),
        AIMessage(
            "",
            id="3",
            tool_calls=[{"id": "c", "name": "add", "args": {"x": 1}}],
            usage_metadata={"input_tokens": 1, "output_tokens": 2, "total_tokens": 3},
            response_metadata={"model_name": "m"},
        ),
        ToolMessage("failed", id="4", tool_call_id="c", status="error"),
    ]
    backend = MemoryBackend("c")
    backend.add_messages(from_langchain(messages))
    assert to_langchain(backend.messages) == messages
    assert backend.messages[1].role is Role.DEVELOPER


def test_chunks_and_unsupported_messages():
    assert from_langchain([AIMessageChunk("hi")])[0].role is Role.ASSISTANT
    with pytest.raises(TypeError):
        from_langchain([RemoveMessage(id="1")])
