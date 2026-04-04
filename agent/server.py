from __future__ import annotations
import os
import uuid
from typing import Any
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
import httpx
import json

from agent.session import append_message, get_messages
from agent.llm import ollama_chat
from agent.llm import ollama_chat, parse_tool_proposal
from agent.tools.builtins import build_registry
from agent.tools.schemas import ToolResult
from agent.tools.naming import canonicalize_tool_name
from agent.config import load_policy_config

APP_NAME = "homelab-agent-daemon"
REGISTRY = build_registry()
POLICY = load_policy_config()
_TOOLBELT_SOCK = "/run/homelab-toolbelt.sock"
_TOOLBELT_BASE_URL = "http://toolbelt"  # dummy hostname; required by httpx

def build_tool_system_prompt(allowed_tools: list[str]) -> str:
    allowlist = "\n".join([f"  - {t}" for t in sorted(allowed_tools)])
    # Keep examples JSON-only, no prose around them.
    return f"""
You are a homelab agent that can inspect the host using tools.

If a user asks for system state (containers, logs, disk, memory, firewall, etc),
you MUST respond with EXACTLY a single JSON object and nothing else.

Tool Call Contract (IMPORTANT)
- Propose at most ONE tool call at at time.
- Output MUST be a single JSON object only (no prose, no markdown, no code fences).
- tool_name MUST be EXACTLY one of these (underscores only; never use dots):
{allowlist}

Schema:
{{
  "tool_name": "one_of_the_allowlisted_names",
  "args": {{ ... }},
  "reason": "short reason"
}}

Examples:
{{"tool_name":"docker_ps","args":{{}},"reason":"Need to see which containers are running."}}
{{"tool_name":"docker_logs","args":{{"service":"traefik","lines":200}},"reason":"Need recent Traefik logs."}}
{{"tool_name":"journalctl_unit","args":{{"unit":"docker.service","lines":200}},"reason":"Need recent Docker daemon logs."}}

If no tool is required, reply normally in plain text.
""".strip()

app = FastAPI(title=APP_NAME)

class ChatRequest(BaseModel):
    session_id: str | None = Field(default=None, description="If omitted, server creates one.")
    message: str = Field(min_length=1, max_length=50_000)

class ChatResponse(BaseModel):
    session_id: str
    response: str

async def run_toolbelt(tool_name: str, args: dict[str, Any], timeout_s: float) -> ToolResult:
    transport = httpx.AsyncHTTPTransport(uds=_TOOLBELT_SOCK)

    async with httpx.AsyncClient(
        transport=transport,
        base_url=_TOOLBELT_BASE_URL,
        timeout=timeout_s,
    ) as client:
        resp = await client.post("/run", json={"tool_name": tool_name, "args": args})
        resp.raise_for_status()

        # Toolbelt returns ToolResult JSON
        return ToolResult.model_validate(resp.json())
    
def event(evt: str, **data):
    return json.dumps({"event": evt, **data}) + "\n"

@app.get("/ping")
def ping():
    return {"ok": True, "service": APP_NAME}

@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest, stream: bool = False):
    session_id = req.session_id or str(uuid.uuid4())

    # Persist user message
    append_message(session_id, "user", req.message)

    # Build context (simple: last N messages). Add a tight system prompt.
    messages = [{"role": "system", "content": build_tool_system_prompt(POLICY.allowed_tools)}]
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
            if tool_calls_used >= POLICY.max_tool_calls_per_request:
                return ChatResponse(
                    session_id=session_id,
                    response="Tool call limit reached for this request.",
                )

            tool_name_raw = (proposal.get("tool_name") or "")
            tool_name = canonicalize_tool_name(tool_name_raw)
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

            # Execute via host toolbelt (daemon stays unprivileged / container-local)
            timeout_s = float(spec.timeout_override or POLICY.default_timeout_s)

            # We still build cmd above to keep the daemon’s registry validation meaningful,
            # but we do NOT execute cmd here.
            result = await run_toolbelt(tool_name, args_json, timeout_s=timeout_s)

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

    # Streaming response: agentic tool loop, then stream the final LLM answer.
    async def gen():
        nonlocal messages
        tool_calls_used = 0

        # Tool-calling iterations: non-streaming so we can parse proposals.
        while True:
            yield event("llm_start")

            assistant_text = await ollama_chat(messages, stream=False)
            proposal = parse_tool_proposal(assistant_text)

            # No tool proposed → break out and stream the final answer.
            if not proposal:
                break

            tool_name_raw = (proposal.get("tool_name") or "")
            tool_name = canonicalize_tool_name(tool_name_raw)
            args_json = proposal.get("args") or {}
            reason = (proposal.get("reason") or "").strip()

            yield event("tool_proposed", tool_name=tool_name, args=args_json, reason=reason)

            # Tool call limit check
            if tool_calls_used >= POLICY.max_tool_calls_per_request:
                yield event("tool_rejected", tool_name=tool_name, reason="Tool call limit reached.")
                # Surface limit as the final answer.
                final = "Tool call limit reached for this request."
                append_message(session_id, "assistant", final)
                yield event("assistant_done", text=final)
                return

            # Policy allowlist check
            if tool_name not in POLICY.allowed_tools:
                yield event("tool_rejected", tool_name=tool_name, reason="Not in policy allowlist.")
                final = f"Tool '{tool_name}' is not allowed by policy."
                append_message(session_id, "assistant", final)
                yield event("assistant_done", text=final)
                return

            # Schema validation
            try:
                spec, _ = REGISTRY.validate_args(tool_name, args_json)
            except Exception as exc:
                yield event("tool_rejected", tool_name=tool_name, reason=str(exc))
                final = "Invalid tool name or arguments."
                append_message(session_id, "assistant", final)
                yield event("assistant_done", text=final)
                return

            yield event("tool_validated", tool_name=tool_name)

            # Execute via toolbelt
            timeout_s = float(spec.timeout_override or POLICY.default_timeout_s)
            yield event("tool_exec_start", tool_name=tool_name)

            try:
                result = await run_toolbelt(tool_name, args_json, timeout_s=timeout_s)
            except Exception as exc:
                yield event("error", message=f"Toolbelt error: {exc}")
                return

            tool_calls_used += 1
            yield event(
                "tool_exec_result",
                tool_name=tool_name,
                exit_code=result.exit_code,
                truncated=result.truncated,
            )

            # Stream raw tool output directly — skip LLM summarization.
            yield event("tool_output", stdout=result.stdout, stderr=result.stderr)

            # Persist to session history so future turns have context.
            tool_feedback = (
                f"[TOOL RESULT]\n"
                f"name: {tool_name}\n"
                f"reason: {reason}\n"
                f"exit_code: {result.exit_code}\n"
                f"truncated: {result.truncated}\n\n"
                f"stdout:\n{result.stdout}\n\n"
                f"stderr:\n{result.stderr}\n"
            )
            append_message(session_id, "assistant", assistant_text)
            append_message(session_id, "system", tool_feedback)

            # Rebuild context with tool result and loop again
            # (LLM will see the result and either propose another tool or answer)
            messages = [{"role": "system", "content": build_tool_system_prompt(POLICY.allowed_tools)}]
            messages += get_messages(session_id, limit=30)

        # Stream the final (non-tool) answer.
        yield event("llm_start")
        chunks: list[str] = []
        async for chunk in await ollama_chat(messages, stream=True):
            chunks.append(chunk)
            yield event("assistant_chunk", text=chunk)

        final = "".join(chunks)
        append_message(session_id, "assistant", final)
        yield event("assistant_done", text=final)

    return StreamingResponse(gen(), media_type="application/x-ndjson")
