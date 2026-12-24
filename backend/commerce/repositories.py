"""Read repositories over the existing PostgreSQL SQLAlchemy session.

Transactions and session lifetime belong to the caller. Repositories do not commit.
"""

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload
from ..models import Dish, Profile, Restaurant, UserAddress


class CatalogueRepository:
    def __init__(self, db: Session):
        self.db = db

    def list_restaurants(self, *, city: str | None = None, cuisine: str | None = None,
                         limit: int = 20) -> list[Restaurant]:
        query = select(Restaurant).order_by(Restaurant.id).limit(limit)
        if city:
            query = query.where(Restaurant.city.ilike(city.strip()))
        if cuisine:
            query = query.where(Restaurant.cuisine.ilike(cuisine.strip()))
        return list(self.db.scalars(query))

    def get_restaurant(self, restaurant_id: str) -> Restaurant | None:
        return self.db.scalar(select(Restaurant).options(selectinload(Restaurant.dishes))
                              .where(Restaurant.id == restaurant_id))

    def get_dish(self, dish_id: str) -> Dish | None:
        return self.db.get(Dish, dish_id)

    def search_candidates(self, city: str, cuisine: str | None = None,
                          min_rating: float | None = None) -> list[Restaurant]:
        query = select(Restaurant).options(selectinload(Restaurant.dishes)).where(
            func.lower(Restaurant.city) == city.strip().lower()).order_by(Restaurant.id)
        if cuisine:
            query = query.where(func.lower(Restaurant.cuisine) == cuisine.strip().lower())
        if min_rating is not None:
            query = query.where(Restaurant.rating >= min_rating)
        return list(self.db.scalars(query))


class ProfileRepository:
    def __init__(self, db: Session):
        self.db = db

    def get_profile(self, user_id: str) -> Profile | None:
        return self.db.get(Profile, user_id)

    def get_owned_address(self, user_id: str, address_id: str) -> UserAddress | None:
        return self.db.scalar(select(UserAddress).where(
            UserAddress.id == address_id, UserAddress.user_id == user_id))
