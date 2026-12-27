"""Official MCP SDK registration for Twiggy's eight authenticated tools."""

from collections.abc import Mapping
import json
import logging
import os
from typing import Awaitable, TypeVar

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, TextContent
from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from starlette.applications import Starlette

from ..auth import decode_access_token
from ..db import SessionLocal
from ..diagnostics import error_origin
from ..models import User
from ..commerce.errors import CommerceError
from .contracts import (
    AddToCartInput, AddToCartOutput, CancelOrderInput, CancelOrderOutput, Diet,
    GetMenuInput, GetMenuOutput, PlaceOrderInput, PlaceOrderOutput,
    PreviewOrderInput, PreviewOrderOutput, SearchRestaurantsInput,
    SearchRestaurantsOutput, TrackOrderInput, TrackOrderOutput, ViewCartInput,
    ViewCartOutput,
)
from .handlers import MCPToolHandlers

Output = TypeVar("Output", bound=BaseModel)
logger = logging.getLogger(__name__)


def validated(model: type[Output], **values) -> Output:
    try:
        return model(**values)
    except ValidationError as exc:
        logger.warning("event=mcp_input_rejected model=%s errors=%d", model.__name__, exc.error_count())
        raise ToolError(json.dumps({"code": "INVALID_INPUT", "message": "Invalid tool arguments", "details": {}})) from exc


async def commerce_result(tool_name: str, operation: Awaitable[Output]) -> Output | CallToolResult:
    """Return domain failures through the MCP tool-error channel."""
    try:
        return await operation
    except CommerceError as exc:
        logger.info("event=mcp_commerce_rejected tool=%s code=%s", tool_name, exc.error.code)
        error = exc.error.model_dump(mode="json")
        return CallToolResult(
            content=[TextContent(type="text", text=exc.error.model_dump_json())],
            structured_content={"error": error}, is_error=True,
        )
    except Exception as exc:
        logger.error("event=mcp_commerce_failed tool=%s %s", tool_name, error_origin(exc))
        raise ToolError("Tool execution failed") from None


def bearer_user(headers: Mapping[str, str] | None) -> str:
    """Resolve an access token and require an existing user in the database."""
    authorization = (headers or {}).get("authorization", "")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise PermissionError("Bearer token required")
    try:
        user_id = decode_access_token(token, expected_type="access")["sub"]
    except Exception as exc:
        raise PermissionError("Invalid or expired access token") from exc
    with SessionLocal() as db:
        if db.scalar(select(User.id).where(User.id == user_id)) is None:
            raise PermissionError("Invalid or expired access token")
    return user_id


def create_mcp_http_app(server: MCPServer) -> Starlette:
    """Extend the SDK's loopback allowlists with explicitly configured deployment values."""
    hosts = os.getenv("MCP_ALLOWED_HOSTS", "").split(",")
    origins = os.getenv("MCP_ALLOWED_ORIGINS", "").split(",")
    security = TransportSecuritySettings(
        allowed_hosts=["127.0.0.1:*", "localhost:*", "[::1]:*",
                       *(host.strip() for host in hosts if host.strip())],
        allowed_origins=["http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*",
                         *(origin.strip() for origin in origins if origin.strip())],
    )
    return server.streamable_http_app(stateless_http=True, json_response=True, transport_security=security)


def create_mcp_server(handlers: MCPToolHandlers | None = None) -> MCPServer:
    """Register flat tool arguments and delegate business rules to Commerce."""
    if handlers is None:
        from .gateway import DatabaseCommerceGateway
        handlers = MCPToolHandlers(DatabaseCommerceGateway())
    mcp = MCPServer("twiggy", version="0.1.0")

    @mcp.tool()
    async def search_restaurants(
        ctx: Context, city: str | None = None, query: str | None = None,
        cuisine: str | None = None, diet: Diet | None = None,
        exclude_allergens: list[str] | None = None,
        min_spice_level: int | None = None, max_spice_level: int | None = None,
        max_total_paise: int | None = None, max_total_exclusive_paise: int | None = None,
        min_rating: float | None = None, max_delivery_minutes: int | None = None,
        open_only: bool = True, limit: int = 20,
    ) -> SearchRestaurantsOutput:
        request = validated(SearchRestaurantsInput,
            city=city, query=query, cuisine=cuisine, diet=diet,
            exclude_allergens=exclude_allergens or [], min_spice_level=min_spice_level,
            max_spice_level=max_spice_level, max_total_paise=max_total_paise,
            max_total_exclusive_paise=max_total_exclusive_paise,
            min_rating=min_rating, max_delivery_minutes=max_delivery_minutes,
            open_only=open_only, limit=limit)
        return await commerce_result("search_restaurants", handlers.search_restaurants(bearer_user(ctx.headers), request))

    @mcp.tool()
    async def get_menu(ctx: Context, restaurant_id: str, diet: Diet | None = None,
                       exclude_allergens: list[str] | None = None) -> GetMenuOutput:
        request = validated(GetMenuInput, restaurant_id=restaurant_id, diet=diet,
                               exclude_allergens=exclude_allergens or [])
        return await commerce_result("get_menu", handlers.get_menu(bearer_user(ctx.headers), request))

    @mcp.tool()
    async def add_to_cart(ctx: Context, restaurant_id: str, dish_id: str, quantity: int,
                          replace_dish_id: str | None = None,
                          exclude_allergens: list[str] | None = None,
                          budget_paise: int | None = None,
                          budget_is_exclusive: bool = False) -> AddToCartOutput:
        request = validated(AddToCartInput, restaurant_id=restaurant_id, dish_id=dish_id, quantity=quantity,
            replace_dish_id=replace_dish_id, exclude_allergens=exclude_allergens or [],
            budget_paise=budget_paise, budget_is_exclusive=budget_is_exclusive)
        return await commerce_result("add_to_cart", handlers.add_to_cart(bearer_user(ctx.headers), request))

    @mcp.tool()
    async def view_cart(ctx: Context) -> ViewCartOutput:
        return await commerce_result("view_cart", handlers.view_cart(bearer_user(ctx.headers), ViewCartInput()))

    @mcp.tool()
    async def preview_order(ctx: Context) -> PreviewOrderOutput:
        return await commerce_result("preview_order", handlers.preview_order(bearer_user(ctx.headers), PreviewOrderInput()))

    @mcp.tool()
    async def place_order(ctx: Context, confirmation_id: str, idempotency_key: str,
                          high_value_approved: bool = False) -> PlaceOrderOutput:
        request = validated(PlaceOrderInput, confirmation_id=confirmation_id,
            idempotency_key=idempotency_key, high_value_approved=high_value_approved)
        return await commerce_result("place_order", handlers.place_order(bearer_user(ctx.headers), request))

    @mcp.tool()
    async def track_order(ctx: Context, order_id: str) -> TrackOrderOutput:
        return await commerce_result("track_order", handlers.track_order(bearer_user(ctx.headers),
            validated(TrackOrderInput, order_id=order_id)))

    @mcp.tool()
    async def cancel_order(ctx: Context, order_id: str, reason: str | None = None) -> CancelOrderOutput:
        return await commerce_result("cancel_order", handlers.cancel_order(bearer_user(ctx.headers),
            validated(CancelOrderInput, order_id=order_id, reason=reason)))

    return mcp
