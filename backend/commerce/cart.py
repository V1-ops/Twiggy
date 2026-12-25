"""One transaction per cart request, serialized by the owning user's row lock."""

from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Cart, CartItem, User
from ..mcp.contracts import AddToCartInput, Cart as CartResponse, CartItem as ItemResponse, Dish as DishResponse, ToolWarning, ViewCartOutput
from .delivery import DELIVERY_FEE_PAISE, estimate_minutes, restaurant_is_open, usable_coordinates
from .errors import CommerceError, CommerceErrorCode as Code
from .rules import diet_compatible, matching_allergens, normalize_allergens
from .service import CommerceService


def _valid_allergens(tags) -> bool:
    return isinstance(tags, list) and all(isinstance(tag, str) and tag.strip() for tag in tags)


class CartService:
    def __init__(self, db: Session):
        self.db = db
        self.commerce = CommerceService(db)

    def _cart(self, user_id: str) -> Cart:
        # Lock the user even before the first cart exists, preventing duplicate creation.
        user = self.db.scalar(select(User).where(User.id == user_id).with_for_update())
        if user is None:
            raise CommerceError(Code.PROFILE_NOT_FOUND, "User not found", status_code=404)
        cart = self.db.scalar(select(Cart).where(Cart.user_id == user_id)
                              .execution_options(populate_existing=True))
        if cart is None:
            cart = Cart(id=str(uuid4()), user_id=user_id, version=0, excluded_allergens=[],
                        budget_is_exclusive=False)
            self.db.add(cart)
            self.db.flush()
        return cart

    def _dish_error(self, dish, restaurant_id, profile, excluded):
        if dish.restaurant_id != restaurant_id:
            return Code.DISH_RESTAURANT_MISMATCH, "Dish does not belong to this restaurant"
        if not dish.available:
            return Code.DISH_UNAVAILABLE, "Dish is unavailable"
        if not diet_compatible(dish.veg_type, dish.jain_friendly, profile.diet):
            return Code.DIET_CONFLICT, "Dish conflicts with your saved diet"
        if matching_allergens(dish.allergens, profile.allergens, excluded):
            return Code.ALLERGEN_CONFLICT, "Dish contains an excluded allergen"
        return None

    def _response(self, cart, profile, items, restaurant, excluded, budget, exclusive,
                  *, enforce=False) -> ViewCartOutput:
        lines = []
        warnings = []
        def warn(code, message):
            if enforce and code != Code.LOCATION_REQUIRED:
                raise CommerceError(code, message)
            if not any(warning.code == code for warning in warnings):
                warnings.append(ToolWarning(code=code, message=message))

        for dish, quantity in sorted(items.values(), key=lambda item: item[0].id):
            if (dish.veg_type not in {"veg", "egg", "nonveg"} or profile.diet is None
                    or not isinstance(dish.jain_friendly, bool)
                    or not _valid_allergens(profile.allergens) or not _valid_allergens(dish.allergens)):
                raise CommerceError(Code.SAFETY_DATA_MISSING, "Cannot verify dish safety data")
            error = self._dish_error(dish, restaurant.id, profile, excluded)
            if error:
                warn(*error)
            data = {key: getattr(dish, key) for key in (
                "restaurant_id", "name", "veg_type", "jain_friendly", "spice_level",
                "allergens", "price_paise", "prep_minutes", "rating", "available")}
            lines.append(ItemResponse(dish=DishResponse(dish_id=dish.id, **data),
                                      quantity=quantity, line_total_paise=dish.price_paise * quantity))
        subtotal = sum(line.line_total_paise for line in lines)
        fee = DELIVERY_FEE_PAISE if lines else 0
        total = subtotal + fee
        if lines and budget is not None and (total > budget or (exclusive and total == budget)):
            warn(Code.BUDGET_EXCEEDED, "Final payable total exceeds the budget")
        eta = None
        if lines:
            if not restaurant_is_open(restaurant.is_open, restaurant.open_hours):
                warn(Code.RESTAURANT_CLOSED, "Restaurant is closed")
            address = (self.commerce.profiles.get_owned_address(cart.user_id, profile.default_address_id)
                       if profile.default_address_id else None)
            if (address and usable_coordinates(address.latitude, address.longitude)
                    and usable_coordinates(restaurant.latitude, restaurant.longitude)):
                # Dishes cook in parallel; quantities do not multiply preparation time.
                eta = estimate_minutes(restaurant.latitude, restaurant.longitude, address.latitude,
                                       address.longitude, max(line.dish.prep_minutes for line in lines))
            else:
                warn(Code.LOCATION_REQUIRED, "Save a default delivery address with coordinates for ETA")
        return ViewCartOutput(cart=CartResponse(cart_id=cart.id, version=cart.version,
            restaurant_id=restaurant.id if lines else None, items=lines, subtotal_paise=subtotal,
            delivery_fee_paise=fee, total_paise=total, estimated_delivery_minutes=eta,
            budget_paise=budget), warnings=warnings)

    def _budget(self, profile, cart, payload=None):
        limits = [(profile.default_budget_paise, False), (cart.budget_paise, cart.budget_is_exclusive)]
        if payload:
            limits.append((payload.budget_paise, payload.budget_is_exclusive))
        limits = [(value, exclusive) for value, exclusive in limits if value is not None]
        return min(limits, key=lambda limit: (limit[0], not limit[1])) if limits else (None, False)

    def view(self, user_id: str) -> ViewCartOutput:
        cart = self._cart(user_id)
        profile = self.commerce._profile(user_id)
        items = {item.dish_id: (item.dish, item.quantity) for item in cart.items}
        restaurant = self.commerce.get_restaurant(cart.restaurant_id) if items else None
        budget, exclusive = self._budget(profile, cart)
        return self._response(cart, profile, items, restaurant, cart.excluded_allergens,
                              budget, exclusive)

    def update(self, user_id: str, payload: AddToCartInput) -> ViewCartOutput:
        cart = self._cart(user_id)
        profile = self.commerce._profile(user_id)
        restaurant = self.commerce.get_restaurant(payload.restaurant_id)
        dish = self.commerce.catalogue.get_dish(payload.dish_id)
        if dish is None:
            raise CommerceError(Code.DISH_NOT_FOUND, "Dish not found", status_code=404)
        if cart.items and cart.restaurant_id != restaurant.id:
            raise CommerceError(Code.MIXED_RESTAURANT_CART, "Clear your cart before selecting another restaurant")
        items = {item.dish_id: (item.dish, item.quantity) for item in cart.items}
        if payload.replace_dish_id:
            if payload.replace_dish_id not in items:
                raise CommerceError(Code.DISH_NOT_FOUND, "Dish to replace is not in your cart", status_code=404)
            del items[payload.replace_dish_id]
        if payload.quantity == 0:
            if dish.id not in items and dish.restaurant_id != restaurant.id:
                raise CommerceError(Code.DISH_RESTAURANT_MISMATCH, "Dish does not belong to this restaurant")
            items.pop(dish.id, None)
        else:
            items[dish.id] = (dish, payload.quantity)
        excluded = normalize_allergens([*cart.excluded_allergens, *payload.exclude_allergens])
        budget, exclusive = self._budget(profile, cart, payload)
        # Removal must remain possible after a restaurant closes or restrictions change.
        response = self._response(cart, profile, items, restaurant, excluded, budget, exclusive,
                                  enforce=payload.quantity > 0)
        # All validation happens before changing stored items; replacements are atomic.
        for item in list(cart.items):
            if item.dish_id not in items:
                cart.items.remove(item)
            else:
                item.quantity = items[item.dish_id][1]
        existing = {item.dish_id for item in cart.items}
        for dish_id, (item_dish, quantity) in items.items():
            if dish_id not in existing:
                cart.items.append(CartItem(dish_id=dish_id, dish=item_dish, quantity=quantity))
        cart.restaurant_id = restaurant.id if items else None
        cart.excluded_allergens = excluded if items else []
        cart.budget_paise = budget if items else None
        cart.budget_is_exclusive = exclusive if items else False
        cart.version += 1
        response.cart.version = cart.version
        if not items:
            response.cart.budget_paise = profile.default_budget_paise
        return response
