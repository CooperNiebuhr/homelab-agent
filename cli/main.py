from __future__ import annotations
import json
import os
import uuid
import typer
import httpx
from rich.console import Console
from rich.prompt import Prompt

app = typer.Typer(add_completion=False)
console = Console()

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
    console.print(r.json())

@app.command()
def chat(stream: bool = True):
    sid = _load_session_id()
    console.print(f"[dim]daemon={DAEMON_URL} session={sid}[/dim]")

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
                console.print("\nAssistant")
                for line in r.iter_lines():
                    if not line:
                        continue

                    data = json.loads(line)

                    evt = data.get("event")

                    if evt == "llm_start":
                        console.print("[dim]LLM generating...[/dim]")

                    elif evt == "assistant_chunk":
                        console.print(data.get("text", ""), end="")

                    elif evt == "assistant_done":
                        console.print()
        else:
            r = httpx.post(
                f"{DAEMON_URL}/chat",
                json={"session_id": sid, "message": msg},
                timeout=None,
            )
            r.raise_for_status()
            console.print("\nAssistant")
            console.print(r.json()["response"])

def main():
    app()

if __name__ == "__main__":
    main()