from __future__ import annotations
import os
import uuid
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from agent.session import append_message, get_messages
from agent.llm import ollama_chat
from agent.llm import ollama_chat, parse_tool_proposal
from agent.tools.builtins import build_registry
from agent.tools.runner import run_command
from agent.config import load_policy_config

APP_NAME = "homelab-agent-daemon"
REGISTRY = build_registry()
POLICY = load_policy_config()
MAX_TOOL_CALLS = 4

TOOL_SYSTEM_PROMPT = """You are a local homelab coding/debug assistant. Be concise.

You may request a tool call when needed by replying with EXACTLY a single JSON object and nothing else:
{"tool_name": "...", "args": {...}, "reason": "..."}

Rules:
- Only request tools to inspect state (read-only). Never propose changes.
- args must match the tool schema. If no args, use {}.
- If you don't need a tool, reply with normal text (no JSON).
- After you receive a [TOOL RESULT], produce the final answer for the user (normal text)."""

app = FastAPI(title=APP_NAME)

class ChatRequest(BaseModel):
    session_id: str | None = Field(default=None, description="If omitted, server creates one.")
    message: str = Field(min_length=1, max_length=50_000)

class ChatResponse(BaseModel):
    session_id: str
    response: str

@app.get("/ping")
def ping():
    return {"ok": True, "service": APP_NAME}

@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest, stream: bool = False):
    session_id = req.session_id or str(uuid.uuid4())

    # Persist user message
    append_message(session_id, "user", req.message)

    # Build context (simple: last N messages). Add a tight system prompt.
    messages = [{"role": "system", "content": TOOL_SYSTEM_PROMPT}]
    messages += get_messages(session_id, limit=30)

    if not stream:
        tool_calls_used = 0

        while True:
            assistant_text = await ollama_chat(messages, stream=False)

            proposal = parse_tool_proposal(assistant_text)

            # No tool requested → return normally
            if not proposal:
                append_message(session_id, "assistant", assistant_text)
                return ChatResponse(session_id=session_id, response=assistant_text)

            # Tool requested
            if tool_calls_used >= MAX_TOOL_CALLS:
                return ChatResponse(
                    session_id=session_id,
                    response="Tool call limit reached for this request.",
                )

            tool_name = (proposal.get("tool_name") or "").strip()
            args_json = proposal.get("args") or {}
            reason = (proposal.get("reason") or "").strip()

            # Policy allowlist check
            if tool_name not in POLICY.allowed_tools:
                return ChatResponse(
                    session_id=session_id,
                    response=f"Tool '{tool_name}' is not allowed by policy.",
                )

            # Validate tool + args
            try:
                spec, validated_args = REGISTRY.validate_args(tool_name, args_json)
            except Exception:
                return ChatResponse(
                    session_id=session_id,
                    response="Invalid tool name or arguments.",
                )

            # Build command list
            try:
                cmd = spec.command_builder(validated_args)
            except Exception:
                return ChatResponse(
                    session_id=session_id,
                    response="Failed to construct tool command.",
                )

            # Execute safely
            timeout_s = int(spec.timeout_override or POLICY.default_timeout_s)
            result = run_command(
                cmd,
                timeout_s=timeout_s,
                max_output_bytes=POLICY.max_output_bytes,
            )

            tool_calls_used += 1

            # Feed tool result back into LLM
            tool_feedback = (
                f"[TOOL RESULT]\n"
                f"name: {tool_name}\n"
                f"reason: {reason}\n"
                f"exit_code: {result.exit_code}\n"
                f"truncated: {result.truncated}\n\n"
                f"stdout:\n{result.stdout}\n\n"
                f"stderr:\n{result.stderr}\n"
            )

            # Append assistant proposal + tool output into context
            append_message(session_id, "assistant", assistant_text)
            append_message(session_id, "system", tool_feedback)

            messages = [{"role": "system", "content": "You are a local homelab coding/debug assistant. Be concise. Ask for logs/commands when needed."}]
            messages += get_messages(session_id, limit=30)

            # Loop once more to produce final answer

    # Streaming response: send chunks as text/plain; CLI just prints.
    async def gen():
        chunks = []
        async for chunk in await ollama_chat(messages, stream=True):
            chunks.append(chunk)
            yield chunk
        append_message(session_id, "assistant", "".join(chunks))

    return StreamingResponse(gen(), media_type="text/plain")
