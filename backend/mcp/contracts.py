"""Pydantic input and output contracts for Twiggy's eight MCP tools.

These models are deliberately independent of FastAPI and the MCP SDK. The
Commerce service, MCP adapter, Genie, and evaluation runner can all share the
same validation and serialization rules.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Diet(StrEnum):
    VEG = "veg"
    JAIN = "jain"
    EGGETARIAN = "eggetarian"
    NONVEG = "nonveg"


class VegType(StrEnum):
    VEG = "veg"
    EGG = "egg"
    NONVEG = "nonveg"


class OrderStatus(StrEnum):
    PLACED = "PLACED"
    ACCEPTED = "ACCEPTED"
    PREPARING = "PREPARING"
    OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Dish(StrictModel):
    dish_id: str = Field(min_length=1)
    restaurant_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    veg_type: VegType
    jain_friendly: bool
    spice_level: int = Field(ge=0, le=5)
    allergens: list[str] = Field(default_factory=list)
    price_paise: int = Field(ge=0)
    prep_minutes: int = Field(ge=0)
    rating: float = Field(ge=0, le=5)
    available: bool = True


class CartItem(StrictModel):
    dish: Dish
    quantity: int = Field(ge=1, le=20)
    line_total_paise: int = Field(ge=0)


class Cart(StrictModel):
    cart_id: str | None = None
    version: int = Field(default=0, ge=0)
    restaurant_id: str | None = None
    items: list[CartItem] = Field(default_factory=list)
    subtotal_paise: int = Field(default=0, ge=0)
    delivery_fee_paise: int = Field(default=0, ge=0)
    other_fees_paise: int = Field(default=0, ge=0)
    total_paise: int = Field(default=0, ge=0)
    estimated_delivery_minutes: int | None = Field(default=None, ge=0)
    budget_paise: int | None = Field(default=None, ge=0)


class RestaurantMatch(StrictModel):
    restaurant_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    city: str = Field(min_length=1)
    cuisine: str = Field(min_length=1)
    rating: float = Field(ge=0, le=5)
    is_open: bool
    matching_dishes: list["MatchingDish"] = Field(default_factory=list)


class MatchingDish(StrictModel):
    dish: Dish
    estimated_delivery_minutes: int | None = Field(default=None, ge=0)
    final_total_paise: int = Field(ge=0)


class SearchRestaurantsInput(StrictModel):
    city: str | None = Field(default=None, min_length=1)
    query: str | None = Field(default=None, min_length=1)
    cuisine: str | None = Field(default=None, min_length=1)
    diet: Diet | None = None
    exclude_allergens: list[str] = Field(default_factory=list)
    min_spice_level: int | None = Field(default=None, ge=0, le=5)
    max_spice_level: int | None = Field(default=None, ge=0, le=5)
    max_total_paise: int | None = Field(default=None, ge=0)
    max_total_exclusive_paise: int | None = Field(default=None, gt=0)
    min_rating: float | None = Field(default=None, ge=0, le=5)
    max_delivery_minutes: int | None = Field(default=None, gt=0)
    open_only: bool = True
    limit: int = Field(default=20, ge=1, le=50)

    @model_validator(mode="after")
    def validate_ranges(self) -> "SearchRestaurantsInput":
        if (
            self.min_spice_level is not None
            and self.max_spice_level is not None
            and self.min_spice_level > self.max_spice_level
        ):
            raise ValueError("min_spice_level cannot exceed max_spice_level")
        if self.max_total_paise is not None and self.max_total_exclusive_paise is not None:
            raise ValueError("supply only one total-price maximum")
        return self

    @field_validator("exclude_allergens")
    @classmethod
    def normalize_allergens(cls, values: list[str]) -> list[str]:
        return sorted({value.strip().lower() for value in values if value.strip()})


class SearchRestaurantsOutput(StrictModel):
    restaurants: list[RestaurantMatch] = Field(default_factory=list)


class GetMenuInput(StrictModel):
    restaurant_id: str = Field(min_length=1)
    diet: Diet | None = None
    exclude_allergens: list[str] = Field(default_factory=list)


class GetMenuOutput(StrictModel):
    restaurant_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    city: str = Field(min_length=1)
    is_open: bool
    dishes: list[Dish] = Field(default_factory=list)


class AddToCartInput(StrictModel):
    restaurant_id: str = Field(min_length=1)
    dish_id: str = Field(min_length=1)
    quantity: int = Field(ge=0, le=20, strict=True)
    replace_dish_id: str | None = Field(default=None, min_length=1)
    exclude_allergens: list[str] = Field(default_factory=list)
    budget_paise: int | None = Field(default=None, ge=0)
    budget_is_exclusive: bool = False

    @model_validator(mode="after")
    def validate_swap(self) -> "AddToCartInput":
        if self.replace_dish_id == self.dish_id:
            raise ValueError("replace_dish_id must differ from dish_id")
        if self.replace_dish_id is not None and self.quantity == 0:
            raise ValueError("a swap requires a positive quantity")
        return self


class AddToCartOutput(StrictModel):
    cart: Cart


class ViewCartInput(StrictModel):
    pass


class ViewCartOutput(StrictModel):
    cart: Cart
    warnings: list["ToolWarning"] = Field(default_factory=list)


class PreviewOrderInput(StrictModel):
    pass


class PreviewOrderOutput(StrictModel):
    cart: Cart
    confirmation_id: str = Field(min_length=1)
    expires_at: str = Field(min_length=1)
    requires_extra_confirmation: bool


class PlaceOrderInput(StrictModel):
    confirmation_id: str = Field(min_length=1)
    high_value_approved: bool = Field(default=False, strict=True)
    idempotency_key: str = Field(min_length=8, max_length=200)


class Order(StrictModel):
    order_id: str = Field(min_length=1)
    status: OrderStatus
    items: list[CartItem] = Field(default_factory=list)
    total_paise: int = Field(ge=0)
    estimated_delivery_minutes: int | None = Field(default=None, ge=0)
    created_at: str = Field(min_length=1)


class PlaceOrderOutput(StrictModel):
    order: Order


class TrackOrderInput(StrictModel):
    order_id: str = Field(min_length=1)


class StatusEvent(StrictModel):
    status: OrderStatus
    timestamp: str = Field(min_length=1)


class TrackOrderOutput(StrictModel):
    order: Order
    status_history: list[StatusEvent] = Field(default_factory=list)


class CancelOrderInput(StrictModel):
    order_id: str = Field(min_length=1)
    reason: str | None = Field(default=None, max_length=500)


class CancelOrderOutput(StrictModel):
    order_id: str = Field(min_length=1)
    status: OrderStatus = OrderStatus.CANCELLED
    cancelled_at: str = Field(min_length=1)


class ToolWarning(StrictModel):
    code: str = Field(min_length=1)
    message: str = Field(min_length=1)


class ToolError(StrictModel):
    code: str = Field(min_length=1)
    message: str = Field(min_length=1)
    details: dict[str, Any] = Field(default_factory=dict)


class ToolExecutionError(Exception):
    """A commerce validation or authorization failure for an MCP tool."""

    def __init__(self, error: ToolError):
        self.error = error
        super().__init__(error.message)

