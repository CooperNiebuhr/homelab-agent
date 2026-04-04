# agent/tools/naming.py
from __future__ import annotations

TOOL_ALIASES: dict[str, str] = {
    # common dot-style variants some models emit
    "docker.ps": "docker_ps",
    "docker.logs": "docker_logs",
    "docker.compose.ps": "docker_compose_ps",
    "journalctl.unit": "journalctl_unit",
}

def canonicalize_tool_name(name: str) -> str:
    """
    Normalize tool names to reduce LLM formatting drift.
    - trim
    - lower
    - '.' -> '_'
    - apply explicit alias map
    """
    raw = (name or "").strip()
    if not raw:
        return ""
    lowered = raw.lower()
    if lowered in TOOL_ALIASES:
        return TOOL_ALIASES[lowered]
    return lowered.replace(".", "_")