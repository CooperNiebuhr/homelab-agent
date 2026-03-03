# toolbelt/server.py
from __future__ import annotations

import os
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import fcntl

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
TOOLBELT_LOG_PATH = Path(os.getenv("TOOLBELT_LOG_PATH", "/var/log/homelab-toolbelt/toolruns.jsonl"))
TOOLBELT_LOG_MAX_STDIO = int(os.getenv("TOOLBELT_LOG_MAX_STDIO", "200000"))  # 200KB per field

app = FastAPI(title=APP_NAME)


def _clip(s: str, n: int) -> str:
    s = s or ""
    return s if len(s) <= n else (s[:n] + f"\n...[truncated {len(s)-n} chars]")

def _append_jsonl(path: Path, obj: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(obj, ensure_ascii=False)
    # Use a simple file lock so concurrent requests don't interleave lines.
    with path.open("a", encoding="utf-8") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        f.write(line + "\n")
        f.flush()
        os.fsync(f.fileno())
        fcntl.flock(f.fileno(), fcntl.LOCK_UN)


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

    # 6) log the execution (normalized + truncated) for auditing/debugging
    run_id = str(uuid.uuid4())
    ts = datetime.now(timezone.utc).isoformat()

    event = {
        "run_id": run_id,
        "ts": ts,
        # This is the JSON as received (what the LLM/daemon sent)
        "llm_json": {
            "tool_name": req.tool_name,
            "args": req.args,
        },
        # Toolbelt-internal normalization/validation
        "canonical_tool_name": tool_name,
        "validated_args": (
            validated_args.model_dump()
            if hasattr(validated_args, "model_dump")
            else validated_args
        ),
        "cmd": cmd,
        # Execution result
        "result": {
            "exit_code": result.exit_code,
            "truncated": result.truncated,
            "stdout": _clip(result.stdout, TOOLBELT_LOG_MAX_STDIO),
            "stderr": _clip(result.stderr, TOOLBELT_LOG_MAX_STDIO),
        },
    }

    try:
        _append_jsonl(TOOLBELT_LOG_PATH, event)
    except Exception as e:
        # Don't fail the tool execution because audit logging failed.
        # Keep this minimal to avoid recursion/serialization issues.
        print(f"[toolbelt] audit log write failed: {type(e).__name__}: {e}")

        
    # 7) return standardized ToolResult JSON
    return result