# homelab-agent

A security-first, locally-hosted AI assistant for homelab system administration. Chat with your server using natural language — the agent translates your questions into safe, read-only system commands and synthesizes the results.

## Architecture

```
┌──────────────────────────────┐
│  CLI  (Typer + Rich)         │  hl chat
│  Interactive terminal UI     │
└──────────┬───────────────────┘
           │ HTTP POST /chat (NDJSON streaming)
           ▼
┌──────────────────────────────┐
│  Agent Daemon  (FastAPI)     │  :6123 (host-local)
│  Session mgmt (SQLite)       │
│  Agentic tool loop           │
│  LLM orchestration (Ollama)  │
└──────────┬───────────────────┘
           │ Unix domain socket
           ▼
┌──────────────────────────────┐
│  Toolbelt Server  (FastAPI)  │  Privileged host process
│  Command execution           │
│  Secret redaction            │
│  Audit logging (JSONL)       │
└──────────────────────────────┘
```

The daemon runs in a container and holds no host privileges. Only the toolbelt — isolated behind a Unix domain socket — can execute commands on the host. Both layers independently validate every tool call against the policy allowlist and Pydantic schemas.

## Built-in Tools

All tools are **read-only** and **non-destructive**.

| Tool | Description |
|------|-------------|
| `docker_ps` | List running containers |
| `docker_logs` | Fetch recent container logs |
| `docker_inspect` | Inspect a container |
| `docker_compose_ps` | Compose stack status |
| `journalctl_unit` | Systemd unit logs |
| `sys_uptime` | System uptime |
| `sys_disk` | Disk usage (`df -h`) |
| `sys_mem` | Memory usage (`free -m`) |
| `net_listen_ports` | Listening TCP/UDP ports |
| `fw_ufw_status` | UFW firewall status |
| `sec_fail2ban_summary` | Fail2Ban status |
| `read_file` | Read a file |
| `list_dir` | List directory contents |
| `grep` | Search file contents |

## Quick Start

### Prerequisites

- Python 3.11+
- [Ollama](https://ollama.com) running with `qwen2.5:7b-instruct` (or configure your own model)
- Docker & Docker Compose (for containerised deployment)

### Run Locally

```bash
# Install
pip install -e .

# Start the daemon (terminal 1)
export OLLAMA_BASE_URL=http://localhost:11434
export OLLAMA_MODEL=qwen2.5:7b-instruct
python -m agent.server

# Chat (terminal 2)
hl chat
```

### Run with Docker

```bash
docker compose -f docker-compose.dev.yml up -d
```

The daemon binds to `127.0.0.1:6123` — it never listens on external interfaces.

## Configuration

### Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `OLLAMA_BASE_URL` | `http://ollama:11434` | Ollama API endpoint |
| `OLLAMA_MODEL` | `qwen2.5:7b-instruct` | Model to use for inference |
| `AGENT_DB_PATH` | `/data/agent.db` | SQLite session database path |
| `HL_DAEMON_URL` | `http://127.0.0.1:6123` | Daemon URL (CLI) |
| `TOOLBELT_LOG_PATH` | `/var/log/homelab-toolbelt/toolruns.jsonl` | Audit log location |

### Policy (`configs/policy.json`)

Controls which tools are allowed, execution timeouts, output caps, and the per-request tool call limit.

```json
{
  "allowed_tools": ["docker_ps", "docker_logs", "..."],
  "default_timeout_s": 30,
  "max_output_bytes": 65536,
  "max_tool_calls_per_request": 8
}
```

## Adding a New Tool

1. Define a Pydantic args model in [schemas.py](agent/tools/schemas.py)
2. Write a command builder function in [builtins.py](agent/tools/builtins.py) — must return `list[str]`, no `shell=True`
3. Register it in `build_registry()`
4. Add the tool name to `allowed_tools` in [policy.json](configs/policy.json)

## Safety Model

- **No arbitrary command execution.** Every tool is an explicit, allowlisted function.
- **No `shell=True`.** Commands are built as argument lists and executed directly.
- **Defense in depth.** Policy allowlist enforced in both the daemon and the toolbelt.
- **Schema validation.** All tool arguments validated via Pydantic before execution.
- **Secret redaction.** API keys, tokens, PEM blocks, and auth headers are stripped from output.
- **Output caps.** Per-tool and total output truncation prevents context window flooding.
- **Audit trail.** Every tool execution is logged to a JSONL file with full request/response data.

## Tech Stack

Python 3.11+ · FastAPI · Uvicorn · Pydantic · httpx · Typer · Rich · SQLite · Ollama · Docker
