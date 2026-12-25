"""One stateless MCP connection per chat turn, using the caller's credentials."""

import httpx

from ..mcp.contracts import ToolError, ToolExecutionError
from ..mcp.tool_catalog import TOOL_DEFINITIONS

TOOLS = {tool.name: tool for tool in TOOL_DEFINITIONS}


class CommerceTools:
    def __init__(self, app, authorization: str):
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
            base_url="http://127.0.0.1:8000",
            headers={"Authorization": authorization, "Accept": "application/json, text/event-stream"},
        )
        self.calls: list[str] = []

    async def call(self, name: str, **arguments):
        """Use Phase 5's stateless JSON transport and validate both directions."""
        tool = TOOLS[name]
        payload = tool.input_model.model_validate(arguments).model_dump(mode="json", exclude_none=True)
        self.calls.append(name)
        try:
            response = await self.client.post("/mcp", json={
                "jsonrpc": "2.0", "id": len(self.calls), "method": "tools/call",
                "params": {"name": name, "arguments": payload},
            })
            response.raise_for_status()
            result = response.json()["result"]
            if result.get("isError"):
                raise ToolExecutionError(ToolError.model_validate(result["structuredContent"]["error"]))
            return tool.output_model.model_validate(result["structuredContent"])
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            raise ToolExecutionError(ToolError(
                code="SERVICE_UNAVAILABLE",
                message="I couldn't verify the result. Check your cart or order before retrying.",
            )) from exc
