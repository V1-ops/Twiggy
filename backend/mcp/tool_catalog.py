"""Machine-readable catalogue of the eight required Twiggy MCP tools."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Type

from pydantic import BaseModel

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


@dataclass(frozen=True, slots=True)
class ToolDefinition:
    name: str
    description: str
    input_model: Type[BaseModel]
    output_model: Type[BaseModel]


TOOL_DEFINITIONS: tuple[ToolDefinition, ...] = (
    ToolDefinition("search_restaurants", "Find restaurants and matching dishes.", SearchRestaurantsInput, SearchRestaurantsOutput),
    ToolDefinition("get_menu", "Retrieve a restaurant menu.", GetMenuInput, GetMenuOutput),
    ToolDefinition("add_to_cart", "Set, remove, or swap a dish in the user's cart.", AddToCartInput, AddToCartOutput),
    ToolDefinition("view_cart", "Show the authenticated user's current cart.", ViewCartInput, ViewCartOutput),
    ToolDefinition("preview_order", "Validate the cart and create a temporary confirmation.", PreviewOrderInput, PreviewOrderOutput),
    ToolDefinition("place_order", "Place an order using a valid preview confirmation.", PlaceOrderInput, PlaceOrderOutput),
    ToolDefinition("track_order", "Show the status of an owned order.", TrackOrderInput, TrackOrderOutput),
    ToolDefinition("cancel_order", "Cancel an eligible owned order.", CancelOrderInput, CancelOrderOutput),
)

