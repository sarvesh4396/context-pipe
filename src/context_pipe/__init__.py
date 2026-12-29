"""Conversation history for LLM applications: storage, compaction and trimming."""

from context_pipe.backends.base import AbstractBackend, ConflictError
from context_pipe.backends.memory import MemoryBackend
from context_pipe.compactors import AbstractCompactor, OpenAICompactor, SimpleCompactor
from context_pipe.engine import CompactionEngine, CompactionPolicy, ContextSize, WipeMode
from context_pipe.schemas import (
    Conversation,
    ConversationInfo,
    Message,
    Role,
    Summary,
    ToolCall,
    estimate_tokens,
)

__all__ = [
    "AbstractBackend",
    "AbstractCompactor",
    "CompactionEngine",
    "CompactionPolicy",
    "ConflictError",
    "ContextSize",
    "Conversation",
    "ConversationInfo",
    "MemoryBackend",
    "Message",
    "OpenAICompactor",
    "Role",
    "SimpleCompactor",
    "Summary",
    "ToolCall",
    "WipeMode",
    "estimate_tokens",
]
