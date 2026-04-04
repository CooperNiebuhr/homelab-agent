# agent/tools/builtins.py
from __future__ import annotations

from pathlib import Path
from typing import List

from agent.tools.registry import ToolRegistry, ToolSpec
from agent.tools.schemas import (
    DockerComposePsArgs,
    DockerLogsArgs,
    JournalctlUnitArgs,
    NoArgs,
)


# ---------------------------
# Command builders (no shell)
# ---------------------------

def _sys_uptime(_: NoArgs) -> list[str]:
    return ["uptime"]


def _sys_disk(_: NoArgs) -> list[str]:
    return ["df", "-h"]


def _sys_mem(_: NoArgs) -> list[str]:
    return ["free", "-m"]


def _net_listen_ports(_: NoArgs) -> list[str]:
    # -t tcp, -u udp, -l listening, -p process, -n numeric
    return ["ss", "-tulpn"]


def _fw_ufw_status(_: NoArgs) -> list[str]:
    return ["ufw", "status", "verbose"]


def _sec_fail2ban_summary(_: NoArgs) -> list[str]:
    # Keep it conservative: top-level status only.
    # Later you can add an optional arg to query a specific jail.
    return ["fail2ban-client", "status"]


def _docker_ps(_: NoArgs) -> list[str]:
    return ["docker", "ps"]


def _docker_compose_ps(a: DockerComposePsArgs) -> list[str]:
    # Interpret stack_path as a compose file path OR a directory containing docker-compose.yml.
    p: Path = a.stack_path
    if p.suffix in {".yml", ".yaml"}:
        return ["docker", "compose", "-f", str(p), "ps"]
    # Default compose filename
    return ["docker", "compose", "-f", str(p / "docker-compose.yml"), "ps"]


def _docker_logs(a: DockerLogsArgs) -> list[str]:
    # Using --tail to cap output at source
    return ["docker", "logs", "--tail", str(a.lines), a.service]


def _journalctl_unit(a: JournalctlUnitArgs) -> list[str]:
    # --no-pager avoids blocking; -n caps output
    return ["journalctl", "-u", a.unit, "-n", str(a.lines), "--no-pager"]


# ---------------------------
# Registry builder
# ---------------------------

def build_registry() -> ToolRegistry:
    """
    Create a ToolRegistry preloaded with initial read-only tools.
    """
    reg = ToolRegistry()

    reg.register(
        ToolSpec(
            name="sys_uptime",
            description="Show system uptime.",
            args_model=NoArgs,
            command_builder=_sys_uptime,
        )
    )

    reg.register(
        ToolSpec(
            name="sys_disk",
            description="Show disk usage (df -h).",
            args_model=NoArgs,
            command_builder=_sys_disk,
        )
    )

    reg.register(
        ToolSpec(
            name="sys_mem",
            description="Show memory usage (free -m).",
            args_model=NoArgs,
            command_builder=_sys_mem,
        )
    )

    reg.register(
        ToolSpec(
            name="net_listen_ports",
            description="List listening TCP/UDP ports (ss -tulpn).",
            args_model=NoArgs,
            command_builder=_net_listen_ports,
        )
    )

    reg.register(
        ToolSpec(
            name="fw_ufw_status",
            description="Show UFW firewall status (verbose).",
            args_model=NoArgs,
            command_builder=_fw_ufw_status,
        )
    )

    reg.register(
        ToolSpec(
            name="sec_fail2ban_summary",
            description="Show Fail2Ban status summary.",
            args_model=NoArgs,
            command_builder=_sec_fail2ban_summary,
        )
    )

    reg.register(
        ToolSpec(
            name="docker_ps",
            description="List running Docker containers.",
            args_model=NoArgs,
            command_builder=_docker_ps,
        )
    )

    reg.register(
        ToolSpec(
            name="docker_compose_ps",
            description="Show docker compose service status for a stack path (file or directory).",
            args_model=DockerComposePsArgs,
            command_builder=_docker_compose_ps,
        )
    )

    reg.register(
        ToolSpec(
            name="docker_logs",
            description="Fetch recent Docker logs for a service (capped).",
            args_model=DockerLogsArgs,
            command_builder=_docker_logs,
            timeout_override=10.0,
        )
    )

    reg.register(
        ToolSpec(
            name="journalctl_unit",
            description="Fetch recent systemd logs for a unit (capped).",
            args_model=JournalctlUnitArgs,
            command_builder=_journalctl_unit,
            timeout_override=10.0,
        )
    )

    return reg


def list_tool_names() -> list[str]:
    """Convenience helper for CLI/debug."""
    return build_registry().list_tools()