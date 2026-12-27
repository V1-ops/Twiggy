"""Correlate API and MCP logs without recording request data or exception messages."""

import logging
import os
from contextvars import ContextVar
from time import monotonic
from traceback import walk_tb
from uuid import uuid4

from starlette.datastructures import MutableHeaders
from starlette.requests import ClientDisconnect
from starlette.responses import PlainTextResponse

REQUEST_ID_HEADER = "X-Request-ID"
request_id = ContextVar("request_id", default=None)
logger = logging.getLogger(__name__)


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id.get() or "-"
        return True


def configure_logging() -> None:
    backend = logging.getLogger("backend")
    level = os.getenv("TWIGGY_LOG_LEVEL", "INFO").strip().upper()
    backend.setLevel(logging.getLevelNamesMapping().get(level, logging.INFO))
    backend.propagate = False  # The MCP SDK also configures a root log handler.
    if not backend.handlers:
        handler = logging.StreamHandler()
        handler.addFilter(RequestIdFilter())
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s %(name)s:%(lineno)d request_id=%(request_id)s %(message)s",
        ))
        backend.addHandler(handler)
    logging.getLogger("uvicorn.error").addFilter(redact_server_error)


def error_origin(exc: BaseException) -> str:
    """Return stack locations without exception text, source lines, or local values."""
    frames = [(frame.f_globals.get("__name__", "?"), frame.f_code.co_name, line)
              for frame, line in walk_tb(exc.__traceback__)]
    locations = [frame for frame in frames if frame[0].startswith("backend.")]
    if frames and frames[-1] not in locations:
        locations.append(frames[-1])
    trace = " > ".join(f"{module}.{function}:{line}" for module, function, line in locations)
    return f"exception={type(exc).__name__} origin={trace or '-'}"


def redact_server_error(record: logging.LogRecord) -> bool:
    """Keep Uvicorn's duplicate ASGI traceback from printing sensitive values."""
    if record.exc_info and record.exc_info[1] is not None and record.msg == "Exception in ASGI application\n":
        record.msg = "ASGI application failed %s"
        record.args = (error_origin(record.exc_info[1]),)
        record.exc_info = None
        record.exc_text = None
    return True


class RequestLoggingMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # In-process MCP requests inherit the outer chat turn's context.
        current_id = request_id.get() or uuid4().hex
        token = request_id.set(current_id)
        start = monotonic()
        status = None

        def route_name():
            if scope["path"].rstrip("/") == "/mcp":
                return "/mcp"
            return getattr(scope.get("route"), "path", "unmatched")

        async def send_with_id(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = current_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except ClientDisconnect:
            logger.info("event=client_disconnected method=%s route=%s", scope["method"], route_name())
            raise
        except Exception as exc:
            logger.error("event=request_failed method=%s route=%s %s", scope["method"], route_name(), error_origin(exc))
            if status is None:
                await PlainTextResponse("Internal Server Error", status_code=500)(scope, receive, send_with_id)
            raise
        finally:
            if status is not None:
                level = logging.ERROR if status >= 500 else logging.WARNING if status >= 400 else logging.INFO
                endpoint = scope.get("endpoint")
                handler = getattr(endpoint, "__qualname__", "-")
                module = getattr(endpoint, "__module__", "-")
                logger.log(level, "event=request_finished method=%s route=%s status=%d handler=%s.%s duration_ms=%d",
                           scope["method"], route_name(), status, module, handler, (monotonic() - start) * 1000)
            request_id.reset(token)
