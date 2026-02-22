from __future__ import annotations
import os
import json
import httpx
import json
from typing import Any, Optional


OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://ollama:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:7b-instruct")

async def ollama_chat(messages: list[dict], *, stream: bool = False):
    """
    Calls Ollama /api/chat.
    messages: [{"role":"system|user|assistant","content":"..."}]
    """
    url = f"{OLLAMA_BASE_URL}/api/chat"
    payload = {"model": OLLAMA_MODEL, "messages": messages, "stream": stream}

    timeout = httpx.Timeout(connect=5.0, read=None, write=30.0, pool=30.0)
    client = httpx.AsyncClient(timeout=timeout)

    if not stream:
        resp = await client.post(url, json=payload)
        resp.raise_for_status()
        data = resp.json()
        await client.aclose()
        return data["message"]["content"]

    # streaming case: yield assistant content chunks
    async def gen():
        try:
            async with client.stream("POST", url, json=payload) as r:
                r.raise_for_status()
                async for line in r.aiter_lines():
                    if not line:
                        continue
                    # Ollama streams JSON per line
                    # Example: {"message":{"role":"assistant","content":"..."}, "done":false}
                    try:
                        obj = json.loads(line)
                    except Exception:
                        continue
                    msg = (obj.get("message") or {}).get("content") or ""
                    if msg:
                        yield msg
                    if obj.get("done") is True:
                        break
        finally:
            await client.aclose()

    return gen()


def parse_tool_proposal(text: str) -> Optional[dict[str, Any]]:
    if not text:
        return None

    s = text.strip()

    # Strip markdown fences if present
    if s.startswith("```"):
        # remove leading ```json or ``` and trailing ```
        s = s.strip("`").strip()
        # best-effort: keep only between first { and last }
        # (handles cases like ```json\n{...}\n```)
    start = s.find("{")
    end = s.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None

    candidate = s[start : end + 1]

    try:
        obj = json.loads(candidate)
    except Exception:
        return None

    if not isinstance(obj, dict):
        return None

    if "tool_name" in obj and "args" in obj:
        return obj

    return None