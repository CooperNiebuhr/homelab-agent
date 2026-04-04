# cli/events.py
from __future__ import annotations
from enum import Enum


class AgentEvent(str, Enum):
    LLM_START = "llm_start"
    TOOL_PROPOSED = "tool_proposed"
    TOOL_VALIDATED = "tool_validated"
    TOOL_REJECTED = "tool_rejected"
    TOOL_EXEC_START = "tool_exec_start"
    TOOL_EXEC_RESULT = "tool_exec_result"
    TOOL_OUTPUT = "tool_output"
    ASSISTANT_TEXT = "assistant_text"
    ERROR = "error"