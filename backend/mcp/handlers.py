"""MCP tool adapters over a Commerce service.

The handlers own the stable tool boundary. Business rules and persistence stay
inside the injected CommerceGateway, so the same checks can be used by normal
HTTP endpoints and by Genie.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from .contracts import (
    AddToCartInput,
    AddToCartOutput,
    CancelOrderInput,
    CancelOrderOutput,
    GetMenuInput,
    GetMenuOutput,
    PlaceOrderInput,
    PlaceOrderOutput,
    PreviewOrderInput,
    PreviewOrderOutput,
    SearchRestaurantsInput,
    SearchRestaurantsOutput,
    TrackOrderInput,
    TrackOrderOutput,
    ViewCartInput,
    ViewCartOutput,
)


class CommerceGateway(Protocol):
    """Operations the MCP layer expects from the Commerce service."""

    async def search_restaurants(self, user_id: str, request: SearchRestaurantsInput) -> SearchRestaurantsOutput: ...

    async def get_menu(self, user_id: str, request: GetMenuInput) -> GetMenuOutput: ...

    async def add_to_cart(self, user_id: str, request: AddToCartInput) -> AddToCartOutput: ...

    async def view_cart(self, user_id: str, request: ViewCartInput) -> ViewCartOutput: ...

    async def preview_order(self, user_id: str, request: PreviewOrderInput) -> PreviewOrderOutput: ...

    async def place_order(self, user_id: str, request: PlaceOrderInput) -> PlaceOrderOutput: ...

    async def track_order(self, user_id: str, request: TrackOrderInput) -> TrackOrderOutput: ...

    async def cancel_order(self, user_id: str, request: CancelOrderInput) -> CancelOrderOutput: ...


@dataclass(slots=True)
class MCPToolHandlers:
    """Typed adapters used by both an MCP server and direct integration tests."""

    commerce: CommerceGateway

    async def search_restaurants(self, user_id: str, request: SearchRestaurantsInput) -> SearchRestaurantsOutput:
        return await self.commerce.search_restaurants(user_id, request)

    async def get_menu(self, user_id: str, request: GetMenuInput) -> GetMenuOutput:
        return await self.commerce.get_menu(user_id, request)

    async def add_to_cart(self, user_id: str, request: AddToCartInput) -> AddToCartOutput:
        return await self.commerce.add_to_cart(user_id, request)

    async def view_cart(self, user_id: str, request: ViewCartInput) -> ViewCartOutput:
        return await self.commerce.view_cart(user_id, request)

    async def preview_order(self, user_id: str, request: PreviewOrderInput) -> PreviewOrderOutput:
        return await self.commerce.preview_order(user_id, request)

    async def place_order(self, user_id: str, request: PlaceOrderInput) -> PlaceOrderOutput:
        return await self.commerce.place_order(user_id, request)

    async def track_order(self, user_id: str, request: TrackOrderInput) -> TrackOrderOutput:
        return await self.commerce.track_order(user_id, request)

    async def cancel_order(self, user_id: str, request: CancelOrderInput) -> CancelOrderOutput:
        return await self.commerce.cancel_order(user_id, request)

