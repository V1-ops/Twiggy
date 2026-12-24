"""Optional official MCP SDK wiring for the typed Twiggy handlers.

The SDK is imported inside ``create_mcp_server`` so contracts can be imported
and validated before the `mcp` package is installed. Authentication is supplied
by the caller through ``user_id_resolver``; this keeps bearer-token handling at
the HTTP boundary and prevents tools from accepting a user ID in their input.
"""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from typing import Any

from .contracts import (
    AddToCartInput,
    CancelOrderInput,
    GetMenuInput,
    PlaceOrderInput,
    PreviewOrderInput,
    SearchRestaurantsInput,
    TrackOrderInput,
    ViewCartInput,
)
from .handlers import MCPToolHandlers


async def _resolve_user_id(resolver: Callable[[Any], str | Awaitable[str]], context: Any) -> str:
    user_id = resolver(context)
    if inspect.isawaitable(user_id):
        user_id = await user_id
    if not user_id:
        raise PermissionError("authenticated user is required")
    return user_id


def create_mcp_server(
    handlers: MCPToolHandlers,
    user_id_resolver: Callable[[Any], str | Awaitable[str]],
) -> Any:
    """Register all eight tools on an official FastMCP server.

    ``user_id_resolver`` must validate the bearer token from the transport and
    return the authenticated user's ID. The concrete resolver depends on the
    deployment's authentication middleware.
    """

    try:
        from mcp.server.fastmcp import Context, FastMCP
    except ImportError as exc:  # pragma: no cover - exercised only without dependency
        raise RuntimeError("Install requirements.txt before creating the MCP server") from exc

    mcp = FastMCP("twiggy")

    @mcp.tool()
    async def search_restaurants(request: SearchRestaurantsInput, context: Context) -> dict[str, Any]:
        user_id = await _resolve_user_id(user_id_resolver, context)
        return (await handlers.search_restaurants(user_id, request)).model_dump(mode="json")

    @mcp.tool()
    async def get_menu(request: GetMenuInput, context: Context) -> dict[str, Any]:
        user_id = await _resolve_user_id(user_id_resolver, context)
        return (await handlers.get_menu(user_id, request)).model_dump(mode="json")

    @mcp.tool()
    async def add_to_cart(request: AddToCartInput, context: Context) -> dict[str, Any]:
        user_id = await _resolve_user_id(user_id_resolver, context)
        return (await handlers.add_to_cart(user_id, request)).model_dump(mode="json")

    @mcp.tool()
    async def view_cart(request: ViewCartInput, context: Context) -> dict[str, Any]:
        user_id = await _resolve_user_id(user_id_resolver, context)
        return (await handlers.view_cart(user_id, request)).model_dump(mode="json")

    @mcp.tool()
    async def preview_order(request: PreviewOrderInput, context: Context) -> dict[str, Any]:
        user_id = await _resolve_user_id(user_id_resolver, context)
        return (await handlers.preview_order(user_id, request)).model_dump(mode="json")

    @mcp.tool()
    async def place_order(request: PlaceOrderInput, context: Context) -> dict[str, Any]:
        user_id = await _resolve_user_id(user_id_resolver, context)
        return (await handlers.place_order(user_id, request)).model_dump(mode="json")

    @mcp.tool()
    async def track_order(request: TrackOrderInput, context: Context) -> dict[str, Any]:
        user_id = await _resolve_user_id(user_id_resolver, context)
        return (await handlers.track_order(user_id, request)).model_dump(mode="json")

    @mcp.tool()
    async def cancel_order(request: CancelOrderInput, context: Context) -> dict[str, Any]:
        user_id = await _resolve_user_id(user_id_resolver, context)
        return (await handlers.cancel_order(user_id, request)).model_dump(mode="json")

    return mcp

