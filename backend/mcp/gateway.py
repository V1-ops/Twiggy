"""Database-backed MCP adapter over the same Commerce services as the HTTP API."""

from sqlalchemy.orm import Session

from ..catalogue_routes import dish_response, restaurant_response
from ..commerce.cart import CartService
from ..commerce.checkout import CheckoutService
from ..commerce.delivery import restaurant_is_open
from ..commerce.errors import CommerceError, CommerceErrorCode
from ..commerce.orders import OrderService
from ..commerce.search import SearchFilters
from ..commerce.service import CommerceService
from ..db import SessionLocal
from .contracts import (
    AddToCartInput, AddToCartOutput, CancelOrderInput, CancelOrderOutput,
    GetMenuInput, GetMenuOutput, MatchingDish, PlaceOrderInput, PlaceOrderOutput,
    PreviewOrderInput, PreviewOrderOutput, RestaurantMatch, SearchRestaurantsInput,
    SearchRestaurantsOutput, TrackOrderInput, TrackOrderOutput, ViewCartInput,
    ViewCartOutput,
)


class DatabaseCommerceGateway:
    def _run(self, operation):
        with SessionLocal.begin() as db:
            return operation(db)

    async def search_restaurants(self, user_id: str, request: SearchRestaurantsInput) -> SearchRestaurantsOutput:
        def search(db: Session):
            matches = CommerceService(db).search_restaurants(user_id, SearchFilters.model_validate(request.model_dump()))
            return SearchRestaurantsOutput(restaurants=[
                RestaurantMatch(restaurant_id=restaurant.id, name=restaurant.name,
                    city=restaurant.city, cuisine=restaurant.cuisine, rating=restaurant.rating,
                    is_open=opened, matching_dishes=[
                        MatchingDish(dish=dish_response(dish).model_dump(),
                            estimated_delivery_minutes=eta, final_total_paise=total)
                        for dish, eta, total in dishes])
                for restaurant, opened, dishes in matches])
        return self._run(search)

    async def get_menu(self, user_id: str, request: GetMenuInput) -> GetMenuOutput:
        def menu(db: Session):
            restaurant, dishes = CommerceService(db).get_menu(
                request.restaurant_id, diet=request.diet,
                exclude_allergens=request.exclude_allergens, user_id=user_id)
            return GetMenuOutput(restaurant_id=restaurant.id, name=restaurant.name,
                city=restaurant.city,
                is_open=restaurant_is_open(restaurant.is_open, restaurant.open_hours),
                dishes=[dish_response(dish).model_dump() for dish in dishes])
        return self._run(menu)

    async def add_to_cart(self, user_id: str, request: AddToCartInput) -> AddToCartOutput:
        return self._run(lambda db: AddToCartOutput(cart=CartService(db).update(user_id, request).cart))

    async def view_cart(self, user_id: str, request: ViewCartInput) -> ViewCartOutput:
        return self._run(lambda db: CartService(db).view(user_id))

    async def preview_order(self, user_id: str, request: PreviewOrderInput) -> PreviewOrderOutput:
        return self._run(lambda db: CheckoutService(db).preview(user_id))

    async def place_order(self, user_id: str, request: PlaceOrderInput) -> PlaceOrderOutput:
        return self._run(lambda db: CheckoutService(db).place_order(user_id, request))

    async def track_order(self, user_id: str, request: TrackOrderInput) -> TrackOrderOutput:
        return self._run(lambda db: OrderService(db).track_order(user_id, request.order_id))

    async def cancel_order(self, user_id: str, request: CancelOrderInput) -> CancelOrderOutput:
        # An elapsed transition must survive even when cancellation is too late.
        with SessionLocal() as db:
            try:
                result = OrderService(db).cancel_order(user_id, request.order_id)
            except CommerceError as exc:
                if exc.error.code == CommerceErrorCode.ORDER_CANNOT_BE_CANCELLED:
                    db.commit()
                raise
            db.commit()
            return result
