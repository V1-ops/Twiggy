"""Persisted checkout previews. The caller owns commit and rollback."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from typing import Callable
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..mcp.contracts import Order as OrderResponse, PlaceOrderInput, PlaceOrderOutput, PreviewOrderOutput
from ..models import Cart, CheckoutConfirmation, Dish, Order, OrderItem, OrderStatusEvent, Profile, Restaurant, UserAddress
from . import cart as cart_module
from .cart import CartService
from .errors import CommerceError, CommerceErrorCode as Code

CONFIRMATION_TTL = timedelta(minutes=10)
HIGH_VALUE_PAISE = 200000


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def as_utc(value: datetime) -> datetime:
    # SQLite returns naive values for timezone-aware columns. Stored times are UTC.
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


class CheckoutService:
    def __init__(self, db: Session, *, clock: Callable[[], datetime] = utc_now):
        self.db = db
        self.clock = clock
        self.carts = CartService(db)

    def _review(self, cart: Cart, confirmation: CheckoutConfirmation | None = None):
        """Read current checkout values under the cart owner's lock."""
        profile = self.db.get(Profile, cart.user_id, with_for_update=True, populate_existing=True)
        if profile is None:
            raise CommerceError(Code.PROFILE_NOT_FOUND, "Complete your profile to use checkout", status_code=404)
        restaurant = self.db.get(Restaurant, cart.restaurant_id, with_for_update=True,
                                 populate_existing=True) if cart.restaurant_id else None
        address = self.db.scalar(select(UserAddress).where(
            UserAddress.id == profile.default_address_id, UserAddress.user_id == cart.user_id
        ).with_for_update().execution_options(populate_existing=True))
        # Lock all dishes in a consistent order and refresh the cart's joined objects.
        dish_ids = [item.dish_id for item in cart.items]
        self.db.scalars(select(Dish).where(Dish.id.in_(dish_ids)).order_by(Dish.id)
                        .with_for_update().execution_options(populate_existing=True)).all()
        budget, exclusive = self.carts._budget(profile, cart)
        snapshot = {
            "cart_id": cart.id, "cart_version": cart.version,
            "restaurant": None if restaurant is None else {
                key: getattr(restaurant, key) for key in
                ("id", "is_open", "open_hours", "latitude", "longitude")},
            "profile": {key: getattr(profile, key) for key in
                ("diet", "allergens", "city", "default_budget_paise", "default_address_id")},
            "address": None if address is None else {key: getattr(address, key) for key in
                ("id", "label", "address_line", "city", "latitude", "longitude")},
            "excluded_allergens": cart.excluded_allergens,
            "cart_budget_paise": cart.budget_paise,
            "cart_budget_is_exclusive": cart.budget_is_exclusive,
            "items": [{"quantity": item.quantity, "dish": {
                key: getattr(item.dish, key) for key in (
                    "id", "restaurant_id", "name", "veg_type", "jain_friendly", "spice_level",
                    "allergens", "price_paise", "prep_minutes", "rating", "available")}}
                for item in sorted(cart.items, key=lambda row: row.dish_id)],
        }
        snapshot["delivery_fee_paise"] = cart_module.DELIVERY_FEE_PAISE
        snapshot["other_fees_paise"] = 0
        if confirmation and (confirmation.cart_id != cart.id or confirmation.cart_version != cart.version
                             or confirmation.snapshot != snapshot):
            raise CommerceError(Code.CONFIRMATION_STALE, "Checkout details changed. Request a new preview.")
        if not cart.items:
            raise CommerceError(Code.CART_EMPTY, "Add items before requesting checkout")
        if restaurant is None:
            raise CommerceError(Code.RESTAURANT_NOT_FOUND, "Restaurant not found", status_code=404)
        result = self.carts._response(cart, profile,
            {item.dish_id: (item.dish, item.quantity) for item in cart.items},
            restaurant, cart.excluded_allergens, budget, exclusive, enforce=True)
        # Cart additions allow a location warning. Checkout must have a destination.
        if result.warnings:
            warning = result.warnings[0]
            raise CommerceError(Code(warning.code), warning.message)
        return result.cart, snapshot

    def preview(self, user_id: str) -> PreviewOrderOutput:
        response, snapshot = self._review(self.carts._cart(user_id))
        now = as_utc(self.clock())
        confirmation = CheckoutConfirmation(
            id=str(uuid4()), user_id=user_id, cart_id=response.cart_id,
            cart_version=response.version, snapshot=deepcopy(snapshot),
            created_at=now, expires_at=now + CONFIRMATION_TTL)
        self.db.add(confirmation)
        self.db.flush()
        return PreviewOrderOutput(cart=response, confirmation_id=confirmation.id,
            expires_at=confirmation.expires_at.isoformat(),
            requires_extra_confirmation=response.total_paise > HIGH_VALUE_PAISE)

    def _unexpired_confirmation(self, user_id: str, confirmation_id: str) -> CheckoutConfirmation:
        confirmation = self.db.scalar(select(CheckoutConfirmation).where(
            CheckoutConfirmation.id == confirmation_id,
            CheckoutConfirmation.user_id == user_id
        ).with_for_update().execution_options(populate_existing=True))
        if confirmation is None:
            raise CommerceError(Code.CONFIRMATION_INVALID, "Confirmation not found", status_code=404)
        if as_utc(self.clock()) >= as_utc(confirmation.expires_at):
            raise CommerceError(Code.CONFIRMATION_EXPIRED, "Request a new checkout preview")
        return confirmation

    def _validate(self, cart: Cart, confirmation_id: str, high_value_approved: bool):
        confirmation = self._unexpired_confirmation(cart.user_id, confirmation_id)
        if confirmation.consumed_at is not None:
            raise CommerceError(Code.CONFIRMATION_ALREADY_USED, "Confirmation has already been used")
        response, _ = self._review(cart, confirmation)
        # Acquiring the state locks may have waited beyond the expiry boundary.
        if as_utc(self.clock()) >= as_utc(confirmation.expires_at):
            raise CommerceError(Code.CONFIRMATION_EXPIRED, "Request a new checkout preview")
        if response.total_paise > HIGH_VALUE_PAISE and high_value_approved is not True:
            raise CommerceError(Code.HIGH_VALUE_CONFIRMATION_REQUIRED, "Approve this high-value preview explicitly")
        return confirmation, response

    def validate_confirmation(self, user_id: str, confirmation_id: str, *,
                              high_value_approved: bool = False) -> CheckoutConfirmation:
        confirmation, _ = self._validate(self.carts._cart(user_id), confirmation_id, high_value_approved)
        return confirmation

    def _consume(self, confirmation: CheckoutConfirmation) -> None:
        now = as_utc(self.clock())
        if now >= as_utc(confirmation.expires_at):
            raise CommerceError(Code.CONFIRMATION_EXPIRED, "Request a new checkout preview")
        confirmation.consumed_at = now
        self.db.flush()

    def consume_confirmation(self, user_id: str, confirmation_id: str, *,
                             high_value_approved: bool = False) -> CheckoutConfirmation:
        confirmation = self.validate_confirmation(user_id, confirmation_id, high_value_approved=high_value_approved)
        self._consume(confirmation)
        return confirmation

    def place_order(self, user_id: str, request: PlaceOrderInput) -> PlaceOrderOutput:
        # Serialize edits and retries for this owner before checking the key.
        cart = self.carts._cart(user_id)
        previous = self.db.scalar(select(Order).where(
            Order.user_id == user_id, Order.idempotency_key == request.idempotency_key))
        if previous:
            if previous.request_snapshot != request.model_dump():
                raise CommerceError(Code.IDEMPOTENCY_CONFLICT, "Key already used for another request", status_code=409)
            self._unexpired_confirmation(user_id, request.confirmation_id)
            # Replay the original receipt even if tracking has since advanced.
            return PlaceOrderOutput(order=order_response(previous, status="PLACED"))

        confirmation, quote = self._validate(cart, request.confirmation_id, request.high_value_approved)
        self._consume(confirmation)
        order = Order(
            id=str(uuid4()), user_id=user_id, confirmation_id=confirmation.id,
            idempotency_key=request.idempotency_key, request_snapshot=request.model_dump(),
            restaurant_id=quote.restaurant_id, delivery_address=confirmation.snapshot["address"],
            subtotal_paise=quote.subtotal_paise, delivery_fee_paise=quote.delivery_fee_paise,
            other_fees_paise=quote.other_fees_paise, total_paise=quote.total_paise,
            estimated_delivery_minutes=quote.estimated_delivery_minutes,
            status="PLACED", created_at=confirmation.consumed_at,
            items=[OrderItem(dish_id=line.dish.dish_id, dish_snapshot=line.dish.model_dump(mode="json"),
                             quantity=line.quantity, unit_price_paise=line.dish.price_paise,
                             line_total_paise=line.line_total_paise) for line in quote.items],
            events=[OrderStatusEvent(sequence=0, status="PLACED", occurred_at=confirmation.consumed_at)],
        )
        self.db.add(order)
        cart.items.clear()
        cart.restaurant_id = None
        cart.excluded_allergens = []
        cart.budget_paise = None
        cart.budget_is_exclusive = False
        cart.version += 1
        self.db.flush()
        return PlaceOrderOutput(order=order_response(order))


def order_response(order: Order, *, status: str | None = None) -> OrderResponse:
    return OrderResponse.model_validate({
        "order_id": order.id, "status": status or order.status, "total_paise": order.total_paise,
        "created_at": as_utc(order.created_at).isoformat(),
        "estimated_delivery_minutes": order.estimated_delivery_minutes,
        "items": [{"dish": item.dish_snapshot, "quantity": item.quantity,
                   "line_total_paise": item.line_total_paise}
                  for item in sorted(order.items, key=lambda item: item.dish_id)],
    })
