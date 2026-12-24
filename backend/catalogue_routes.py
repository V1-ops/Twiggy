"""Authenticated read-only catalogue endpoints."""

from __future__ import annotations

from typing import Annotated
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from .auth import get_current_user
from .mcp.contracts import Diet
from .commerce.service import CommerceService, get_commerce_service
from .commerce.errors import CommerceErrorResponse
from .commerce.rules import diet_compatible
from .commerce.search import SearchFilters
from .commerce.delivery import restaurant_is_open
from .models import Dish, Restaurant, User

router = APIRouter(prefix="/api/restaurants", tags=["catalogue"],
                   responses={404: {"model": CommerceErrorResponse}})


class RestaurantResponse(BaseModel):
    restaurant_id: str
    name: str
    city: str
    cuisine: str
    description: str
    latitude: float
    longitude: float
    rating: float
    open_hours: str
    is_open: bool
    price_band: int


class DishResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    dish_id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price_paise: int
    prep_minutes: int
    rating: float
    available: bool


class MenuResponse(RestaurantResponse):
    dishes: list[DishResponse] = Field(default_factory=list)


class MatchingDishResponse(BaseModel):
    dish: DishResponse
    estimated_delivery_minutes: int | None
    final_total_paise: int


class RestaurantSearchMatch(RestaurantResponse):
    matching_dishes: list[MatchingDishResponse]


class RestaurantSearchResponse(BaseModel):
    restaurants: list[RestaurantSearchMatch] = Field(default_factory=list)
    location_required: bool = False


def restaurant_response(restaurant: Restaurant) -> RestaurantResponse:
    return RestaurantResponse(
        restaurant_id=restaurant.id,
        name=restaurant.name,
        city=restaurant.city,
        cuisine=restaurant.cuisine,
        description=restaurant.description,
        latitude=restaurant.latitude,
        longitude=restaurant.longitude,
        rating=restaurant.rating,
        open_hours=restaurant.open_hours,
        is_open=restaurant.is_open,
        price_band=restaurant.price_band,
    )


def dish_response(dish: Dish) -> DishResponse:
    return DishResponse(
        dish_id=dish.id,
        restaurant_id=dish.restaurant_id,
        name=dish.name,
        veg_type=dish.veg_type,
        jain_friendly=dish.jain_friendly,
        spice_level=dish.spice_level,
        allergens=dish.allergens or [],
        price_paise=dish.price_paise,
        prep_minutes=dish.prep_minutes,
        rating=dish.rating,
        available=dish.available,
    )


def diet_matches(dish: Dish, diet: Diet | None) -> bool:
    return diet_compatible(dish.veg_type, dish.jain_friendly, diet)


@router.get("", response_model=list[RestaurantResponse])
def list_restaurants(
    city: str | None = None,
    cuisine: str | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    _: User = Depends(get_current_user),
    commerce: CommerceService = Depends(get_commerce_service),
) -> list[RestaurantResponse]:
    restaurants = commerce.list_restaurants(city=city, cuisine=cuisine, limit=limit)
    return [restaurant_response(restaurant) for restaurant in restaurants]


@router.get("/search", response_model=RestaurantSearchResponse,
            responses={422: {"model": CommerceErrorResponse}})
def search_restaurants(
    filters: Annotated[SearchFilters, Query()],
    user: User = Depends(get_current_user),
    commerce: CommerceService = Depends(get_commerce_service),
) -> RestaurantSearchResponse:
    matches = commerce.search_restaurants(user.id, filters)
    restaurants = []
    for restaurant, opened, dishes in matches:
        base = restaurant_response(restaurant).model_dump()
        base["is_open"] = opened
        restaurants.append(RestaurantSearchMatch(**base, matching_dishes=[
            MatchingDishResponse(dish=dish_response(dish), estimated_delivery_minutes=eta,
                                 final_total_paise=total) for dish, eta, total in dishes]))
    return RestaurantSearchResponse(restaurants=restaurants, location_required=any(
        dish.estimated_delivery_minutes is None for match in restaurants for dish in match.matching_dishes))


@router.get("/{restaurant_id}", response_model=RestaurantResponse)
def get_restaurant(restaurant_id: str, _: User = Depends(get_current_user), commerce: CommerceService = Depends(get_commerce_service)) -> RestaurantResponse:
    restaurant = commerce.get_restaurant(restaurant_id)
    return restaurant_response(restaurant)


@router.get("/{restaurant_id}/dishes", response_model=MenuResponse)
@router.get("/{restaurant_id}/menu", response_model=MenuResponse)
def get_menu(
    restaurant_id: str,
    diet: Diet | None = None,
    exclude_allergens: list[str] = Query(default=[]),
    user: User = Depends(get_current_user),
    commerce: CommerceService = Depends(get_commerce_service),
) -> MenuResponse:
    restaurant, dishes = commerce.get_menu(restaurant_id, diet=diet, exclude_allergens=exclude_allergens,
                                         user_id=user.id)
    base = restaurant_response(restaurant)
    base.is_open = restaurant_is_open(restaurant.is_open, restaurant.open_hours)
    return MenuResponse(**base.model_dump(), dishes=[dish_response(dish) for dish in dishes])
