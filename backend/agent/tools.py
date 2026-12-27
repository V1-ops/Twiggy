"""One stateless MCP connection per chat turn, using the caller's credentials."""

import logging
from collections.abc import Callable
from time import monotonic

import httpx

from ..mcp.contracts import ToolError, ToolExecutionError
from ..mcp.tool_catalog import TOOL_DEFINITIONS
from ..diagnostics import error_origin

TOOLS = {tool.name: tool for tool in TOOL_DEFINITIONS}
logger = logging.getLogger(__name__)


class CommerceTools:
    def __init__(self, app, authorization: str, on_tool: Callable[[str], None] | None = None):
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
            base_url="http://127.0.0.1:8000",
            headers={"Authorization": authorization, "Accept": "application/json, text/event-stream"},
        )
        self.calls: list[str] = []
        self.on_tool = on_tool

    async def call(self, name: str, **arguments):
        """Use Phase 5's stateless JSON transport and validate both directions."""
        tool = TOOLS[name]
        payload = tool.input_model.model_validate(arguments).model_dump(mode="json", exclude_none=True)
        self.calls.append(name)
        started = monotonic()
        logger.info("event=mcp_tool_started tool=%s call=%d", name, len(self.calls))
        if self.on_tool is not None:
            self.on_tool(name)
        try:
            response = await self.client.post("/mcp", json={
                "jsonrpc": "2.0", "id": len(self.calls), "method": "tools/call",
                "params": {"name": name, "arguments": payload},
            })
            response.raise_for_status()
            result = response.json()["result"]
            if result.get("isError"):
                error = ToolError.model_validate(result["structuredContent"]["error"])
                logger.warning("event=mcp_tool_rejected tool=%s code=%s", name, error.code)
                raise ToolExecutionError(error)
            output = tool.output_model.model_validate(result["structuredContent"])
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else "-"
            logger.error("event=mcp_tool_failed tool=%s http_status=%s %s", name, status, error_origin(exc))
            raise ToolExecutionError(ToolError(
                code="SERVICE_UNAVAILABLE",
                message="I couldn't verify the result. Check your cart or order before retrying.",
            )) from exc
        logger.info("event=mcp_tool_finished tool=%s duration_ms=%d", name, (monotonic() - started) * 1000)
        return output
