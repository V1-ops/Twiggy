"""Read-only integration checks against the migrated, seeded PostgreSQL database."""

from backend.commerce.service import CommerceService
from backend.commerce.rules import diet_compatible, matching_allergens
from backend.db import SessionLocal
from backend.commerce.search import SearchFilters
from types import SimpleNamespace


def test_commerce_reads_seeded_postgres_catalogue():
    with SessionLocal() as db:
        service = CommerceService(db)
        restaurant = service.get_restaurant("R001")
        matches = service.list_restaurants(city=restaurant.city, cuisine=restaurant.cuisine, limit=100)
        assert restaurant.id in {match.id for match in matches}
        assert all(match.city == restaurant.city and match.cuisine == restaurant.cuisine for match in matches)
        restaurant, dishes = service.get_menu("R001")
        assert len(dishes) == 25
        assert service.catalogue.get_dish(dishes[0].id).restaurant_id == restaurant.id
        _, safe_dishes = service.get_menu("R001", diet="jain", exclude_allergens=["peanuts"])
        assert all(diet_compatible(dish.veg_type, dish.jain_friendly, "jain")
                   and not matching_allergens(dish.allergens, excluded_allergens=["peanut"])
                   for dish in safe_dishes)
        assert service.list_restaurants(city="No such city") == []
        assert service.profiles.get_profile("nonexistent-commerce-test-user") is None
        assert service.profiles.get_owned_address("nonexistent-commerce-test-user", "missing") is None


def test_seeded_search_cities_allergens_and_descriptions():
    with SessionLocal() as db:
        service = CommerceService(db)
        profile = SimpleNamespace(diet="nonveg", allergens=[], city="Bengaluru",
                                  default_address_id=None, default_budget_paise=None)
        service.profiles = SimpleNamespace(get_profile=lambda _: profile)
        seen = {}
        for city in ("Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"):
            matches = service.search_restaurants("test", SearchFilters(city=city, open_only=False, limit=50))
            assert len(matches) == 20
            assert all(r.city == city for r, _, _ in matches)
            seen.update({r.id: r.description for r, _, _ in matches})
        for restaurant_id in ("R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"):
            assert seen[restaurant_id] == service.get_restaurant(restaurant_id).description
        for allergen in ("dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"):
            profile.allergens = [allergen]
            matches = service.search_restaurants("test", SearchFilters(open_only=False))
            assert matches
            assert all(allergen not in dish.allergens for _, _, dishes in matches for dish, _, _ in dishes)
        profile.allergens = []
        matches = service.search_restaurants("test", SearchFilters(cuisine="south indian", min_rating=4,
                    min_price_paise=10000, max_price_paise=30000, max_spice_level=2, open_only=False))
        assert matches
        for restaurant, _, dishes in matches:
            assert restaurant.cuisine == "South Indian" and restaurant.rating >= 4
            assert all(10000 <= dish.price_paise <= 30000 and dish.spice_level <= 2 for dish, _, _ in dishes)
