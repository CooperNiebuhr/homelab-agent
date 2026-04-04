from __future__ import annotations
import json
import os
import uuid
import typer
import httpx
from rich.prompt import Prompt

from cli.render import LifecycleRenderer

app = typer.Typer(add_completion=False)
renderer = LifecycleRenderer()

DAEMON_URL = os.getenv("HL_DAEMON_URL", "http://127.0.0.1:6123")

SESSION_FILE = os.path.expanduser("~/.config/homelab-agent/session_id")

def _load_session_id() -> str:
    os.makedirs(os.path.dirname(SESSION_FILE), exist_ok=True)
    if os.path.exists(SESSION_FILE):
        return open(SESSION_FILE, "r", encoding="utf-8").read().strip()
    sid = str(uuid.uuid4())
    with open(SESSION_FILE, "w", encoding="utf-8") as f:
        f.write(sid)
    return sid

@app.command()
def ping():
    r = httpx.get(f"{DAEMON_URL}/ping", timeout=5.0)
    r.raise_for_status()
    renderer.ok(str(r.json()))

@app.command()
def chat(stream: bool = True):
    sid = _load_session_id()
    renderer.panel("Session", {"daemon": DAEMON_URL, "session": sid}, border_style="dim")

    while True:
        msg = Prompt.ask("\nYou").strip()
        if msg.lower() in {"exit", "quit", ":q"}:
            break

        if stream:
            with httpx.stream(
                "POST",
                f"{DAEMON_URL}/chat?stream=true",
                json={"session_id": sid, "message": msg},
                timeout=None,
            ) as r:
                r.raise_for_status()
                for line in r.iter_lines():
                    if not line:
                        continue

                    data = json.loads(line)
                    evt = data.get("event")

                    if evt == "llm_start":
                        renderer.set_state("LLM generating...")

                    elif evt == "tool_proposed":
                        tool_name = data.get("tool_name", "")
                        renderer.set_state(f"Tool: {tool_name}")
                        renderer.panel(
                            "Tool Proposed",
                            {"tool": tool_name, "args": data.get("args"), "reason": data.get("reason")},
                        )

                    elif evt == "tool_validated":
                        renderer.ok(f"{data.get('tool_name')} validated")

                    elif evt == "tool_rejected":
                        renderer.clear_state()
                        renderer.fail(f"{data.get('tool_name')} rejected: {data.get('reason')}")

                    elif evt == "tool_exec_start":
                        renderer.set_state(f"Running {data.get('tool_name')}...")

                    elif evt == "tool_exec_result":
                        exit_code = data.get("exit_code", 0)
                        tool_name = data.get("tool_name", "")
                        truncated = data.get("truncated", False)
                        suffix = " (truncated)" if truncated else ""
                        if exit_code == 0:
                            renderer.ok(f"{tool_name} exit={exit_code}{suffix}")
                        else:
                            renderer.fail(f"{tool_name} exit={exit_code}{suffix}")

                    elif evt == "tool_output":
                        renderer.clear_state()
                        stdout = data.get("stdout", "")
                        stderr = data.get("stderr", "")
                        if stdout:
                            print(stdout, end="", flush=True)
                        if stderr:
                            print(stderr, end="", flush=True)

                    elif evt == "assistant_chunk":
                        renderer.clear_state()
                        print(data.get("text", ""), end="", flush=True)

                    elif evt == "assistant_done":
                        renderer.clear_state()

                    elif evt == "error":
                        renderer.clear_state()
                        renderer.fail(data.get("message", "Unknown error"))
        else:
            r = httpx.post(
                f"{DAEMON_URL}/chat",
                json={"session_id": sid, "message": msg},
                timeout=None,
            )
            r.raise_for_status()
            renderer.assistant_text(r.json()["response"])

def main():
    app()

if __name__ == "__main__":
    main()