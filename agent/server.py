from __future__ import annotations
import os
import uuid
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from agent.session import append_message, get_messages
from agent.llm import ollama_chat

APP_NAME = "homelab-agent-daemon"

app = FastAPI(title=APP_NAME)

class ChatRequest(BaseModel):
    session_id: str | None = Field(default=None, description="If omitted, server creates one.")
    message: str = Field(min_length=1, max_length=50_000)

class ChatResponse(BaseModel):
    session_id: str
    response: str

@app.get("/ping")
def ping():
    return {"ok": True, "service": APP_NAME}

@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest, stream: bool = False):
    session_id = req.session_id or str(uuid.uuid4())

    # Persist user message
    append_message(session_id, "user", req.message)

    # Build context (simple: last N messages). Add a tight system prompt.
    messages = [{"role": "system", "content": "You are a local homelab coding/debug assistant. Be concise. Ask for logs/commands when needed."}]
    messages += get_messages(session_id, limit=30)

    if not stream:
        assistant_text = await ollama_chat(messages, stream=False)
        append_message(session_id, "assistant", assistant_text)
        return ChatResponse(session_id=session_id, response=assistant_text)

    # Streaming response: send chunks as text/plain; CLI just prints.
    async def gen():
        chunks = []
        async for chunk in await ollama_chat(messages, stream=True):
            chunks.append(chunk)
            yield chunk
        append_message(session_id, "assistant", "".join(chunks))

    return StreamingResponse(gen(), media_type="text/plain")
