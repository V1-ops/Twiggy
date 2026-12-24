"""Authenticated read-only catalogue endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .auth import get_current_user
from .mcp.contracts import Diet
from .db import get_db
from .models import Dish, Restaurant, User

router = APIRouter(prefix="/api/restaurants", tags=["catalogue"])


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
    if diet is None or diet == Diet.NONVEG:
        return True
    if diet == Diet.VEG:
        return dish.veg_type == "veg"
    if diet == Diet.JAIN:
        return dish.veg_type == "veg" and dish.jain_friendly
    if diet == Diet.EGGETARIAN:
        return dish.veg_type in {"veg", "egg"}
    return False


@router.get("", response_model=list[RestaurantResponse])
def list_restaurants(
    city: str | None = None,
    cuisine: str | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[RestaurantResponse]:
    query = select(Restaurant).order_by(Restaurant.id).limit(limit)
    if city:
        query = query.where(Restaurant.city.ilike(city.strip()))
    if cuisine:
        query = query.where(Restaurant.cuisine.ilike(cuisine.strip()))
    restaurants = db.scalars(query).all()
    return [restaurant_response(restaurant) for restaurant in restaurants]


@router.get("/{restaurant_id}", response_model=RestaurantResponse)
def get_restaurant(restaurant_id: str, _: User = Depends(get_current_user), db: Session = Depends(get_db)) -> RestaurantResponse:
    restaurant = db.get(Restaurant, restaurant_id)
    if restaurant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Restaurant not found")
    return restaurant_response(restaurant)


@router.get("/{restaurant_id}/dishes", response_model=MenuResponse)
def get_menu(
    restaurant_id: str,
    diet: Diet | None = None,
    exclude_allergens: list[str] = Query(default=[]),
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MenuResponse:
    restaurant = db.scalar(select(Restaurant).options(selectinload(Restaurant.dishes)).where(Restaurant.id == restaurant_id))
    if restaurant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Restaurant not found")
    excluded = {value.strip().lower() for value in exclude_allergens if value.strip()}
    dishes = [
        dish for dish in restaurant.dishes
        if diet_matches(dish, diet) and not excluded.intersection(dish.allergens or [])
    ]
    base = restaurant_response(restaurant)
    return MenuResponse(**base.model_dump(), dishes=[dish_response(dish) for dish in dishes])
