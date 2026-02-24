# toolbelt/server.py
from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from pydantic import BaseModel, ConfigDict, Field
from pathlib import Path
from agent.config import load_policy_config

from agent.config import load_policy_config
from agent.tools.builtins import build_registry
from agent.tools.naming import canonicalize_tool_name
from agent.tools.runner import run_command
from agent.tools.schemas import ToolResult

APP_NAME = "homelab-toolbelt"

POLICY = load_policy_config(Path("/srv/repos/homelab-agent/configs/policy.json"))
REGISTRY = build_registry()

app = FastAPI(title=APP_NAME)


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool_name: str = Field(min_length=1, max_length=128)
    args: dict[str, Any] = Field(default_factory=dict)


@app.get("/ping")
def ping() -> dict[str, bool]:
    return {"ok": True}


@app.post("/run", response_model=ToolResult)
def run(req: RunRequest) -> ToolResult:
    # 1) canonicalize (same logic as daemon)
    tool_name = canonicalize_tool_name(req.tool_name)

    if not tool_name:
        return ToolResult(stdout="", stderr="tool_name is required", exit_code=2, truncated=False)

    # 2) allowlist (defense in depth)
    if tool_name not in POLICY.allowed_tools:
        return ToolResult(
            stdout="",
            stderr=f"Tool '{tool_name}' is not allowed by policy.",
            exit_code=126,
            truncated=False,
        )

    # 3) validate args via shared registry + pydantic schemas
    try:
        spec, validated_args = REGISTRY.validate_args(tool_name, req.args)
    except Exception as e:
        return ToolResult(
            stdout="",
            stderr=f"Invalid tool name or arguments: {e}",
            exit_code=2,
            truncated=False,
        )

    # 4) build command using shared ToolSpec builder
    try:
        cmd = spec.command_builder(validated_args)
    except Exception as e:
        return ToolResult(
            stdout="",
            stderr=f"Failed to construct tool command: {e}",
            exit_code=1,
            truncated=False,
        )

    # 5) execute via shared runner
    timeout_s = int(spec.timeout_override or POLICY.default_timeout_s)
    result = run_command(cmd, timeout_s=timeout_s, max_output_bytes=POLICY.max_output_bytes)

    # 6) return standardized ToolResult JSON
    import logging
    import json
    logger = logging.getLogger("toolbelt.audit")
    logger.info("tool_run %s", json.dumps({
        "tool_name": tool_name,
        "args": validated_args,
        "result": {
            "stdout": result.stdout,
            "stderr": result.stderr,
            "exit_code": result.exit_code,
            "truncated": result.truncated
        }
    }, ensure_ascii=False))
    return result