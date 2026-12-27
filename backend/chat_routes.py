"""Authenticated, single-process Genie conversations."""

import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from time import monotonic
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .agent.graph import genie
from .agent.state import ChatResponse, Conversation, Reply
from .agent.tools import CommerceTools
from .auth import get_current_user
from .diagnostics import error_origin
from .mcp.contracts import ToolExecutionError
from .models import User

router = APIRouter(prefix="/api", tags=["Genie"])
logger = logging.getLogger(__name__)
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
            logger.info("event=chat_session_rejected reason=missing_or_expired")
            raise HTTPException(404, "Conversation not found or expired. Start a new conversation.")
        return session
    if len(store) >= MAX_CHATS:
        logger.warning("event=chat_session_rejected reason=capacity")
        raise HTTPException(503, "Too many active conversations. Try again later.")
    session = Session()
    store[user_id, session.chat.id] = session
    return session


async def run_turn(
    payload: ChatRequest, request: Request, session: Session, on_tool: Callable[[str], None] | None = None,
) -> ChatResponse:
    started = monotonic()
    transport = "sse" if on_tool is not None else "json"
    try:
        logger.info("event=chat_turn_started transport=%s", transport)
        chat = session.chat
        text = " ".join(payload.message.casefold().split()).rstrip(".!?")
        tools = CommerceTools(request.app, request.headers["authorization"], on_tool)
        async with tools.client:
            try:
                result = await genie.ainvoke({"text": text, "chat": chat}, context=tools)
                reply = result["reply"]
            except ToolExecutionError as exc:
                # An uncertain placement can be retried with the same idempotency key.
                if exc.error.code != "SERVICE_UNAVAILABLE":
                    chat.clear_review()
                reply = Reply(status="error", message=exc.error.message, error_code=exc.error.code)
            except ValidationError as exc:
                logger.warning("event=chat_validation_failed %s", error_origin(exc))
                chat.clear_review()
                reply = Reply(status="clarify", message="Please check the quantity, budget and time limit.",
                              error_code="INVALID_INPUT")
        response = ChatResponse(conversation_id=chat.id, tools=tools.calls, **reply.model_dump())
        logger.info("event=chat_turn_finished transport=%s status=%s code=%s tools=%d duration_ms=%d",
                    transport, response.status, response.error_code or "-", len(tools.calls), (monotonic() - started) * 1000)
        return response
    finally:
        session.touched = monotonic()
        session.lock.release()


async def lock_session(payload: ChatRequest, request: Request, user: User) -> Session:
    session = session_for(request.app.state.chats, user.id, payload.conversation_id)
    if session.lock.locked():
        logger.info("event=chat_session_rejected reason=turn_in_progress")
        raise HTTPException(409, "Wait for the previous reply before sending another message.")
    await session.lock.acquire()
    return session


@router.post("/chat", response_model=ChatResponse, response_model_exclude_none=True)
async def chat_turn(payload: ChatRequest, request: Request, user: User = Depends(get_current_user)):
    return await run_turn(payload, request, await lock_session(payload, request, user))


@router.post("/chat/stream", response_class=StreamingResponse)
async def stream_chat(payload: ChatRequest, request: Request, user: User = Depends(get_current_user)):
    session = await lock_session(payload, request, user)
    events = asyncio.Queue()

    def tool_started(name: str):
        events.put_nowait({"type": "tool", "name": name})

    async def produce():
        try:
            reply = await run_turn(payload, request, session, tool_started)
            events.put_nowait({"type": "reply", "reply": reply.model_dump(mode="json", exclude_none=True)})
        except Exception as exc:
            logger.error("event=chat_stream_failed %s", error_origin(exc))
            events.put_nowait({
                "type": "error",
                "message": "Genie couldn't finish this request. Check your cart or orders before trying again.",
            })
        finally:
            events.put_nowait(None)

    # A disconnected browser must not interrupt a cart edit or order placement.
    # Keep the turn under the app lifespan so MCP remains available until it finishes.
    request.app.state.chat_turns.create_task(produce())

    async def stream():
        while (event := await events.get()) is not None:
            yield f"data: {json.dumps(event)}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
