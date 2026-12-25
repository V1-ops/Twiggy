"""Authenticated, single-process Genie conversations."""

import asyncio
from dataclasses import dataclass, field
from time import monotonic
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .agent.graph import genie
from .agent.state import ChatResponse, Conversation, Reply
from .agent.tools import CommerceTools
from .auth import get_current_user
from .mcp.contracts import ToolExecutionError
from .models import User

router = APIRouter(prefix="/api", tags=["Genie"])
IDLE_SECONDS = 30 * 60
MAX_CHATS = 1000


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    message: str = Field(min_length=1, max_length=1000)
    conversation_id: UUID | None = None


@dataclass
class Session:
    chat: Conversation = field(default_factory=Conversation)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    touched: float = field(default_factory=monotonic)


def session_for(store: dict, user_id: str, chat_id: UUID | None) -> Session:
    """Called without awaits on the app event loop. Never evict an active turn."""
    now = monotonic()
    for key, session in list(store.items()):
        if not session.lock.locked() and now - session.touched >= IDLE_SECONDS:
            del store[key]
    if chat_id is not None:
        session = store.get((user_id, chat_id))
        if not session:
            raise HTTPException(404, "Conversation not found or expired. Start a new conversation.")
        return session
    if len(store) >= MAX_CHATS:
        raise HTTPException(503, "Too many active conversations. Try again later.")
    session = Session()
    store[user_id, session.chat.id] = session
    return session


@router.post("/chat", response_model=ChatResponse, response_model_exclude_none=True)
async def chat_turn(payload: ChatRequest, request: Request, user: User = Depends(get_current_user)):
    session = session_for(request.app.state.chats, user.id, payload.conversation_id)
    if session.lock.locked():
        raise HTTPException(409, "Wait for the previous reply before sending another message.")
    async with session.lock:
        chat = session.chat
        text = " ".join(payload.message.casefold().split()).rstrip(".!?")
        tools = CommerceTools(request.app, request.headers["authorization"])
        async with tools.client:
            try:
                result = await genie.ainvoke({"text": text, "chat": chat}, context=tools)
                reply = result["reply"]
            except ToolExecutionError as exc:
                # An uncertain placement can be retried with the same idempotency key.
                if exc.error.code != "SERVICE_UNAVAILABLE":
                    chat.clear_review()
                reply = Reply(status="error", message=exc.error.message, error_code=exc.error.code)
            except ValidationError:
                chat.clear_review()
                reply = Reply(status="clarify", message="Please check the quantity, budget and time limit.",
                              error_code="INVALID_INPUT")
        session.touched = monotonic()
        return ChatResponse(conversation_id=chat.id, tools=tools.calls, **reply.model_dump())
