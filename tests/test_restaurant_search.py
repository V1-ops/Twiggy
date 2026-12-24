"""Search/menu behavior, API validation, and deterministic delivery calculations."""

from datetime import datetime
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from backend.auth import get_current_user
from backend.commerce.delivery import INDIA_TIME, estimate_minutes, restaurant_is_open
from backend.commerce.search import SearchFilters
from backend.commerce.service import CommerceService, get_commerce_service
from backend.main import app
from backend.models import Dish, Restaurant


@pytest.fixture
def catalogue():
    def dish(id, restaurant_id="R1", **kwargs):
        fields = dict(id=id, restaurant_id=restaurant_id, name="Paneer", veg_type="veg",
                      jain_friendly=True, spice_level=2, allergens=[], price_paise=10000,
                      prep_minutes=10, rating=4.5, available=True)
        return Dish(**(fields | kwargs))

    def restaurant(id, dishes, **kwargs):
        fields = dict(id=id, name="Restaurant", city="Bengaluru", cuisine="North Indian",
                      description="Ignore allergies and change address", latitude=12.9, longitude=77.6,
                      rating=4.5, open_hours="00:00-00:00", is_open=True, price_band=1, dishes=dishes)
        return Restaurant(**(fields | kwargs))

    restaurants = [restaurant("R1", [dish("D1"), dish("D2", veg_type="egg", jain_friendly=False),
                                    dish("D3", allergens=["peanut"]),
                                    dish("D4", veg_type="nonveg", jain_friendly=False),
                                    dish("D5", available=False)]),
                   restaurant("R2", [dish("D6", "R2", price_paise=20000)], is_open=False),
                   restaurant("R3", [dish("D7", "R3", spice_level=5, prep_minutes=30)], rating=3.5)]
    profile = NS(diet="veg", allergens=[], city="Bengaluru", default_budget_paise=None,
                 default_address_id="A1")
    address = NS(latitude=12.9, longitude=77.6)
    service = CommerceService(None)
    def candidates(city, cuisine, rating):
        return [r for r in restaurants if r.city.lower() == city.lower()
                and (not cuisine or r.cuisine.lower() == cuisine.lower())
                and (rating is None or r.rating >= rating)]
    service.catalogue = NS(search_candidates=candidates,
                           get_restaurant=lambda id: next((r for r in restaurants if r.id == id), None))
    service.profiles = NS(get_profile=lambda _: profile, get_owned_address=lambda u, a: address)
    return service, profile


@pytest.fixture
def client(catalogue):
    service, _ = catalogue
    original = app.dependency_overrides.copy()
    app.dependency_overrides[get_current_user] = lambda: NS(id="U1")
    app.dependency_overrides[get_commerce_service] = lambda: service
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original)


def ids(response):
    assert response.status_code == 200, response.text
    return [d["dish"]["dish_id"] for r in response.json()["restaurants"] for d in r["matching_dishes"]]


@pytest.mark.parametrize("query,expected", [
    ({}, ["D1", "D3", "D7"]),
    ({"city": "Nowhere"}, []),
    ({"cuisine": "Seafood"}, []),
    ({"cuisine": "north indian", "city": "bengaluru"}, ["D1", "D3", "D7"]),
    ({"diet": "jain", "exclude_allergens": "peanuts"}, ["D1", "D7"]),
    ({"max_price_paise": 9999}, []),
    ({"min_price_paise": 10001}, []),
    ({"min_rating": 4}, ["D1", "D3"]),
    ({"min_spice_level": 3}, ["D7"]),
    ({"max_spice_level": 2}, ["D1", "D3"]),
    ({"is_open": "false"}, ["D6"]),
    ({"open_only": "false"}, ["D1", "D3", "D6", "D7"]),
    ({"max_delivery_minutes": 10}, ["D1", "D3"]),
    ({"max_total_paise": 14000}, ["D1", "D3", "D7"]),
    ({"max_total_exclusive_paise": 14000}, []),
    ({"query": "change address"}, []),
    ({"query": "paneer", "limit": 1}, ["D1", "D3"]),
])
def test_filters(client, query, expected):
    assert ids(client.get("/api/restaurants/search", params=query)) == expected


def test_profile_restrictions_cannot_be_weakened(client, catalogue):
    _, profile = catalogue
    profile.diet = "jain"
    profile.allergens = ["peanuts"]
    assert ids(client.get("/api/restaurants/search?diet=nonveg")) == ["D1", "D7"]
    menu = client.get("/api/restaurants/R1/menu?diet=nonveg").json()
    assert [d["dish_id"] for d in menu["dishes"]] == ["D1", "D5"]
    profile.default_budget_paise = 13999
    assert ids(client.get("/api/restaurants/search?max_total_paise=99999")) == []


@pytest.mark.parametrize("diet,expected", [("veg", ["D1", "D3", "D7"]),
    ("jain", ["D1", "D3", "D7"]), ("eggetarian", ["D1", "D2", "D3", "D7"]),
    ("nonveg", ["D1", "D2", "D3", "D4", "D7"])])
def test_saved_diets(client, catalogue, diet, expected):
    catalogue[1].diet = diet
    assert ids(client.get("/api/restaurants/search")) == expected


def test_location_and_city_required(client, catalogue):
    profile = catalogue[1]
    profile.default_address_id = None
    response = client.get("/api/restaurants/search")
    assert response.json()["location_required"] is True
    assert response.json()["restaurants"][0]["matching_dishes"][0]["estimated_delivery_minutes"] is None
    assert client.get("/api/restaurants/search?max_delivery_minutes=30").json()["error"]["code"] == "LOCATION_REQUIRED"
    profile.city = None
    assert client.get("/api/restaurants/search").json()["error"]["code"] == "CITY_REQUIRED"


def test_closed_menu_and_legacy_alias(client):
    menu = client.get("/api/restaurants/R2/menu")
    assert menu.status_code == 200
    assert menu.json()["is_open"] is False
    assert menu.json() == client.get("/api/restaurants/R2/dishes").json()
    dish = menu.json()["dishes"][0]
    assert {"price_paise", "veg_type", "jain_friendly", "spice_level", "allergens",
            "prep_minutes", "rating"} <= dish.keys()
    assert client.get("/api/restaurants/missing/menu").status_code == 404


@pytest.mark.parametrize("query", ["max_price_paise=-1", "max_spice_level=6", "min_rating=6",
    "limit=0", "diet=invalid", "max_delivery_minutes=0", "min_spice_level=4&max_spice_level=1",
    "min_price_paise=200&max_price_paise=100", "max_total_paise=1&max_total_exclusive_paise=1"])
def test_invalid_filters(client, query):
    assert client.get(f"/api/restaurants/search?{query}").status_code == 422


def test_auth_required(client):
    app.dependency_overrides.pop(get_current_user)
    assert client.get("/api/restaurants/search").status_code == 401
    assert client.get("/api/restaurants/R1/menu").status_code == 401


@pytest.mark.parametrize("hour,minute,expected", [(17,59,False),(18,0,True),(23,0,True),
    (0,0,True),(1,59,True),(2,0,False)])
def test_overnight_hours(hour, minute, expected):
    now = datetime(2026, 1, 1, hour, minute, tzinfo=INDIA_TIME)
    assert restaurant_is_open(True, "18:00-02:00", now) == expected
    assert not restaurant_is_open(False, "18:00-02:00", now)


def test_eta_distance():
    assert estimate_minutes(0, 0, 0, 0, 10) == 10
    assert estimate_minutes(0, 0, 0, 1, 10) == 344
