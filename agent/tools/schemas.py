# agent/tools/schemas.py
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, ClassVar, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


# ---------------------------
# Common result model
# ---------------------------

class ToolResult(BaseModel):
    """
    Standardized tool execution result container.
    (Execution not implemented yet; this is just the schema.)
    """
    model_config = ConfigDict(extra="forbid", frozen=True)

    stdout: str = ""
    stderr: str = ""
    exit_code: int = 0
    truncated: bool = False


# ---------------------------
# Base args model
# ---------------------------

class ToolArgs(BaseModel):
    """Base class for all tool arg schemas."""
    model_config = ConfigDict(extra="forbid", frozen=True)


# ---------------------------
# Validators / helpers
# ---------------------------

_SERVICE_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$")
# systemd unit names are flexible; keep it "sane" without being overly strict:
# allow instance units (@), templating, dots, dashes, underscores; require a suffix like ".service" etc.
_UNIT_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9@_.:-]{0,255}\.[a-zA-Z0-9][a-zA-Z0-9-]{0,31}$")


def _validate_sane_service_name(value: str) -> str:
    v = value.strip()
    if not v:
        raise ValueError("service must be non-empty")
    if not _SERVICE_RE.fullmatch(v):
        raise ValueError("service contains invalid characters")
    return v


def _validate_sane_unit_name(value: str) -> str:
    v = value.strip()
    if not v:
        raise ValueError("unit must be non-empty")
    if not _UNIT_RE.fullmatch(v):
        raise ValueError("unit must look like a systemd unit (e.g. ssh.service)")
    return v


def _resolve_and_validate_under_allowed_bases(p: Path, allowed_bases: list[Path]) -> Path:
    """
    Enforce that stack_path is under /srv/compose or ALLOWED_BASE_PATHS.

    Notes:
    - We resolve to a real path (resolving symlinks) to avoid path traversal.
    - We do NOT require the path to exist (schema-only); but if it exists, we validate against its real path.
      If it doesn't exist, we still validate the resolved parent chain best-effort.
    """
    # Make it absolute-ish first
    p = Path(str(p)).expanduser()

    # If relative path is passed, reject (keeps things predictable).
    if not p.is_absolute():
        raise ValueError("stack_path must be an absolute path")

    # Resolve without requiring existence (Py3.11 supports strict=False).
    # This still normalizes ".." etc.
    resolved = p.resolve(strict=False)

    # Compare against real allowed bases
    allowed = [b.resolve(strict=False) for b in allowed_bases]
    if not any(resolved == base or base in resolved.parents for base in allowed):
        allowed_str = ", ".join(str(b) for b in allowed)
        raise ValueError(f"stack_path must be under one of: {allowed_str}")

    return resolved


# ---------------------------
# Tool arg schemas
# ---------------------------

class DockerLogsArgs(ToolArgs):
    """
    docker_logs(service: str, lines: int=200)
    lines bounded: 1-500
    """
    service: str
    lines: int = Field(default=200, ge=1, le=500)

    @field_validator("service")
    @classmethod
    def _service_sane(cls, v: str) -> str:
        return _validate_sane_service_name(v)


class JournalctlUnitArgs(ToolArgs):
    """
    journalctl_unit(unit: str, lines: int=200)
    lines bounded: 1-500
    """
    unit: str
    lines: int = Field(default=200, ge=1, le=500)

    @field_validator("unit")
    @classmethod
    def _unit_sane(cls, v: str) -> str:
        return _validate_sane_unit_name(v)


class DockerComposePsArgs(ToolArgs):
    """
    docker_compose_ps(stack_path: str)
    stack_path must be under ALLOWED_BASE_PATHS (e.g. /srv/compose) 
    """
    # Keep as Path for nicer downstream usage; accept strings too.
    stack_path: Path

    # Restrict base paths here (can be overridden in subclasses/tests if needed).
    ALLOWED_BASE_PATHS: ClassVar[list[Path]] = [Path("/srv/compose")]

    @field_validator("stack_path")
    @classmethod
    def _stack_path_under_allowed_bases(cls, v: Path) -> Path:
        return _resolve_and_validate_under_allowed_bases(v, cls.ALLOWED_BASE_PATHS)


# ---------------------------
# Simple no-arg tools (examples)
# ---------------------------

class NoArgs(ToolArgs):
    """For tools with no arguments (sys_uptime, docker_ps, etc.)."""
    pass


# ---------------------------
# (Optional) Typed tool-call envelope
# ---------------------------

ToolName = Literal[
    "docker_logs",
    "docker_compose_ps",
    "docker_ps",
    "journalctl_unit",
    "sys_uptime",
    "sys_disk",
    "sys_mem",
    "net_listen_ports",
    "fw_ufw_status",
    "sec_fail2ban_summary",
]

class ToolCall(BaseModel):
    """
    A strict, typed envelope for a tool invocation proposal.
    You can keep args as dict until dispatch time, or validate via the per-tool model.
    """
    model_config = ConfigDict(extra="forbid", frozen=True)

    tool_name: ToolName
    # Keep generic; validate against registry schema at dispatch.
    args: dict[str, Any] = Field(default_factory=dict)
    reason: Optional[str] = None