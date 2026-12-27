"""Twiggy Commerce API application entry point."""

import asyncio
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from starlette.responses import JSONResponse

from .commerce.errors import CommerceError, commerce_error_handler
from .auth_routes import router as auth_router
from .profile_routes import router as profile_router
from .eval_routes import router as eval_router
from .catalogue_routes import router as catalogue_router
from .cart_routes import router as cart_router
from .checkout_routes import router as checkout_router
from .order_routes import router as order_router
from .chat_routes import router as chat_router
from .diagnostics import REQUEST_ID_HEADER, RequestLoggingMiddleware, configure_logging
from .mcp.server import bearer_user, create_mcp_server

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    app.state.chats = {}
    # A fresh manager is needed for each startup (including repeated TestClient runs).
    mcp = create_mcp_server()
    mcp_mount.app = mcp.streamable_http_app(stateless_http=True, json_response=True)
    async with mcp.session_manager.run():
        async with asyncio.TaskGroup() as chat_turns:
            app.state.chat_turns = chat_turns
            logger.info("event=api_started")
            yield


class MCPBearerMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"].rstrip("/") == "/mcp":
            headers = {key.decode("latin-1").lower(): value.decode("latin-1")
                       for key, value in scope["headers"]}
            try:
                bearer_user(headers)
            except PermissionError:
                logger.warning("event=mcp_http_auth_rejected")
                await JSONResponse({"detail": "Bearer token required or invalid"},
                                   status_code=401)(scope, receive, send)
                return
        await self.app(scope, receive, send)


class HealthResponse(BaseModel):
    status: str
    service: str


app = FastAPI(
    title="Twiggy Commerce API",
    version="0.1.0",
    description="Commerce backend for Twiggy Genie.",
    lifespan=lifespan,
)
app.add_middleware(MCPBearerMiddleware)
app.add_middleware(RequestLoggingMiddleware)

cors_origins = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ORIGINS",
        "http://127.0.0.1:5173,http://localhost:5173",
    ).split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=[REQUEST_ID_HEADER],
)

app.add_exception_handler(CommerceError, commerce_error_handler)


@app.exception_handler(RequestValidationError)
async def log_request_validation(request, exc: RequestValidationError):
    logger.warning("event=request_validation_failed errors=%d", len(exc.errors()))
    return await request_validation_exception_handler(request, exc)


app.include_router(auth_router)
app.include_router(profile_router)
app.include_router(eval_router)
app.include_router(catalogue_router)
app.include_router(cart_router)
app.include_router(checkout_router)
app.include_router(order_router)
app.include_router(chat_router)


@app.get("/health", response_model=HealthResponse, tags=["system"])
async def health() -> HealthResponse:
    """Return a small readiness response for local checks and deployment probes."""

    return HealthResponse(status="ok", service="twiggy-commerce-api")


app.mount("/", create_mcp_server().streamable_http_app(stateless_http=True, json_response=True))
mcp_mount = app.router.routes[-1]

