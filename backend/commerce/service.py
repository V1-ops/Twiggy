"""Database-backed catalogue search and menus; cart operations live in cart.py."""

from fastapi import Depends
from sqlalchemy.orm import Session
from ..db import get_db
from ..mcp.contracts import Diet
from ..models import Dish, Profile, Restaurant
from .errors import CommerceError, CommerceErrorCode as Code
from .repositories import CatalogueRepository, ProfileRepository
from .rules import diet_compatible, matching_allergens
from .delivery import DELIVERY_FEE_PAISE, estimate_minutes, restaurant_is_open, usable_coordinates
from .search import SearchFilters


CATALOGUE_CITY_ALIASES = dict.fromkeys(
    ("central delhi", "east delhi", "north delhi", "north east delhi",
     "north west delhi", "shahdara", "south delhi", "south east delhi",
     "south west delhi", "west delhi", "new delhi"),
    "Delhi",
)


class CommerceService:
    def __init__(self, db: Session):
        self.catalogue = CatalogueRepository(db)
        self.profiles = ProfileRepository(db)

    def list_restaurants(self, *, city: str | None = None, cuisine: str | None = None,
                         limit: int = 20) -> list[Restaurant]:
        return self.catalogue.list_restaurants(city=city, cuisine=cuisine, limit=limit)

    def get_restaurant(self, restaurant_id: str) -> Restaurant:
        restaurant = self.catalogue.get_restaurant(restaurant_id)
        if restaurant is None:
            raise CommerceError(Code.RESTAURANT_NOT_FOUND, "Restaurant not found", status_code=404)
        return restaurant

    def get_menu(self, restaurant_id: str, *, diet: Diet | None = None,
                 exclude_allergens: list[str] | None = None,
                 user_id: str | None = None) -> tuple[Restaurant, list[Dish]]:
        restaurant = self.get_restaurant(restaurant_id)
        profile = self._profile(user_id) if user_id is not None else None
        dishes = [dish for dish in restaurant.dishes
                  if diet_compatible(dish.veg_type, dish.jain_friendly, diet)
                  and (profile is None or diet_compatible(dish.veg_type, dish.jain_friendly, profile.diet))
                  and dish.allergens is not None
                  and not matching_allergens(dish.allergens,
                      saved_allergens=profile.allergens if profile else [],
                      excluded_allergens=exclude_allergens or [])]
        return restaurant, dishes

    def _profile(self, user_id: str) -> Profile:
        profile = self.profiles.get_profile(user_id)
        if profile is None:
            raise CommerceError(Code.PROFILE_NOT_FOUND, "Complete your profile to use Commerce", status_code=404)
        return profile

    def search_restaurants(self, user_id: str, filters: SearchFilters
                           ) -> list[tuple[Restaurant, bool, list[tuple[Dish, int | None, int]]]]:
        profile = self._profile(user_id)
        city = filters.city or profile.city
        if not city:
            raise CommerceError(Code.CITY_REQUIRED, "Provide a city or save one in your profile")
        city = CATALOGUE_CITY_ALIASES.get(" ".join(city.casefold().split()), city)
        address = (self.profiles.get_owned_address(user_id, profile.default_address_id)
                   if profile.default_address_id else None)
        has_location = address is not None and usable_coordinates(address.latitude, address.longitude)
        if filters.max_delivery_minutes is not None and not has_location:
            raise CommerceError(Code.LOCATION_REQUIRED, "Save a default delivery address with coordinates to filter by ETA")
        budgets = [value for value in (profile.default_budget_paise, filters.max_total_paise) if value is not None]
        budget = min(budgets) if budgets else None
        results = []
        for restaurant in self.catalogue.search_candidates(city, filters.cuisine, filters.min_rating):
            opened = restaurant_is_open(restaurant.is_open, restaurant.open_hours)
            if filters.is_open is not None:
                if opened != filters.is_open:
                    continue
            elif filters.open_only and not opened:
                continue
            matching = []
            for dish in sorted(restaurant.dishes, key=lambda dish: dish.id):
                if not dish.available or dish.allergens is None:
                    continue
                if not diet_compatible(dish.veg_type, dish.jain_friendly, profile.diet):
                    continue
                if not diet_compatible(dish.veg_type, dish.jain_friendly, filters.diet):
                    continue
                if matching_allergens(dish.allergens, profile.allergens, filters.exclude_allergens):
                    continue
                if filters.query and filters.query.casefold() not in f"{restaurant.name} {dish.name}".casefold():
                    continue
                if filters.min_price_paise is not None and dish.price_paise < filters.min_price_paise:
                    continue
                if filters.max_price_paise is not None and dish.price_paise > filters.max_price_paise:
                    continue
                if filters.min_spice_level is not None and dish.spice_level < filters.min_spice_level:
                    continue
                if filters.max_spice_level is not None and dish.spice_level > filters.max_spice_level:
                    continue
                total = dish.price_paise + DELIVERY_FEE_PAISE
                if budget is not None and total > budget:
                    continue
                if filters.max_total_exclusive_paise is not None and total >= filters.max_total_exclusive_paise:
                    continue
                eta = None
                if has_location and usable_coordinates(restaurant.latitude, restaurant.longitude):
                    eta = estimate_minutes(restaurant.latitude, restaurant.longitude,
                                           address.latitude, address.longitude, dish.prep_minutes)
                if filters.max_delivery_minutes is not None and (eta is None or eta > filters.max_delivery_minutes):
                    continue
                matching.append((dish, eta, total))
            if matching:
                results.append((restaurant, opened, matching))
            if len(results) >= filters.limit:
                break
        return results


def get_commerce_service(db: Session = Depends(get_db)) -> CommerceService:
    return CommerceService(db)
