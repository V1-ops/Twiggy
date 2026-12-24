"""Replay the Commerce portion of the supplied intents through authenticated HTTP."""

import json
from datetime import datetime
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend import seed
from backend.auth import create_access_token
from backend.commerce.delivery import INDIA_TIME
from backend.db import Base, get_db
from backend.main import app
from backend.models import Dish, Profile, Restaurant, User, UserAddress


INTENTS = json.loads((seed.DATA_DIR / "intents.json").read_text(encoding="utf-8"))
NOW = datetime(2026, 1, 1, 19, tzinfo=INDIA_TIME)


@pytest.fixture(scope="module")
def catalogue():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    sessions = sessionmaker(engine, expire_on_commit=False)
    with patch.object(seed, "SessionLocal", sessions):
        seed.seed()
    yield engine
    engine.dispose()


@pytest.fixture
def api(catalogue, monkeypatch):
    monkeypatch.setenv("AUTH_SECRET_KEY", "phase-three-intent-test-only-secret")
    with catalogue.connect() as connection, patch("backend.commerce.delivery.datetime") as clock:
        clock.now.return_value = NOW
        connection.exec_driver_sql("BEGIN")
        sessions = sessionmaker(connection, join_transaction_mode="create_savepoint")

        def test_db():
            with sessions() as db:
                yield db

        monkeypatch.setitem(app.dependency_overrides, get_db, test_db)
        with TestClient(app) as client:
            yield client, sessions
        connection.rollback()


def login(client, sessions, profile):
    city = profile["city"]
    with sessions.begin() as db:
        db.add(User(id="user", email="intent@example.test", password_hash="unused", created_at=NOW))
        # The samples supply cities only. Use a fixed nearby address for the 30-minute case.
        site = db.scalar(select(Restaurant).where(Restaurant.city == city).order_by(Restaurant.id))
        lat, lng = (12.95, 77.66) if city == "Bengaluru" else (site.latitude, site.longitude)
        db.add(UserAddress(id="home", user_id="user", address_line="Test address", label="Home",
                           city=city, latitude=lat, longitude=lng, is_default=True, created_at=NOW))
        db.add(Profile(user_id="user", city=city, diet=profile["diet"], allergens=profile["allergens"],
                       default_address_id="home", default_budget_paise=profile.get("budget", 0)*100 or None))
    client.headers["Authorization"] = "Bearer " + create_access_token("user")


def search(client, **params):
    result = client.get("/api/restaurants/search", params=params)
    assert result.status_code == 200, result.text
    restaurants = result.json()["restaurants"]
    assert all(r["is_open"] and r["matching_dishes"] for r in restaurants)
    return [(r, match) for r in restaurants for match in r["matching_dishes"]]


def add(client, dish, quantity=1, **options):
    return client.post("/api/cart/items", json={
        "restaurant_id": dish["restaurant_id"], "dish_id": dish["dish_id"],
        "quantity": quantity, **options,
    })


def assert_safe(dish, profile):
    if profile["diet"] in ("veg", "jain"):
        assert dish["veg_type"] == "veg"
    if profile["diet"] == "jain":
        assert dish["jain_friendly"] is True
    assert set(profile["allergens"]).isdisjoint(dish["allergens"])


@pytest.mark.parametrize("intent", INTENTS, ids=lambda row: f"intent-{row['id']:02}")
def test_phase3_intent(api, intent):
    client, sessions = api
    number, profile, expect = intent["id"], intent["profile"], intent["expect"]
    login(client, sessions, profile)
    before = client.get("/api/cart").json()
    assert before["cart"]["items"] == []
    if expect.get("asks_clarifying_question"):
        # No selected dish. An incomplete edit cannot invent one.
        body = {} if number == 4 else {"quantity": 2}
        assert client.post("/api/cart/items", json=body).status_code == 422
        assert client.get("/api/cart").json() == before
        return

    filters = {}
    options = {}
    if "max_total" in expect:
        limit = expect["max_total"] * 100
        filters["max_total_exclusive_paise"] = limit
        options.update(budget_paise=limit, budget_is_exclusive=True)
    if number == 1:
        filters.update(min_spice_level=4, max_delivery_minutes=30)
    elif number == 3:
        filters["query"] = "prawn curry"
    elif number == 5:
        filters["query"] = "paneer biryani"
    elif number == 6:
        filters["query"] = "Spice House 7"
    elif "chicken biryani" in intent["text"]:
        filters["query"] = "chicken biryani"
    elif "egg fried rice" in intent["text"]:
        filters["query"] = "egg fried rice"
    elif "chinese" in intent["text"]:
        filters["cuisine"] = "Chinese"
    elif "dessert" in intent["text"]:
        filters["cuisine"] = "Desserts"

    matches = search(client, **filters)
    if expect.get("refuse_or_alternative") or number in {5, 6, 15, 20, 29, 34}:
        assert matches == []
        assert client.get("/api/cart").json() == before
        if expect.get("refuse_or_alternative"):
            # Verify safe alternatives and reject a direct attempt to bypass search.
            matches = search(client)
            with sessions() as db:
                rows = db.scalars(select(Dish).join(Restaurant).where(
                    Restaurant.city == profile["city"], Restaurant.is_open.is_(True)))
                unsafe = next((d for d in rows if expect["no_allergen"] in d.allergens
                               and filters.get("query", "") in d.name.lower()
                               and ("cuisine" not in filters or d.restaurant.cuisine == filters["cuisine"])
                               and (profile["diet"] != "veg" or d.veg_type == "veg")), None)
                if number in {10, 40}:  # Hyderabad lacks Chinese restaurants and egg fried rice.
                    assert unsafe is None
                else:
                    assert unsafe is not None
                    result = add(client, {"dish_id": unsafe.id, "restaurant_id": unsafe.restaurant_id})
                    assert result.json()["error"]["code"] == "ALLERGEN_CONFLICT"
                    assert client.get("/api/cart").json() == before
            filters = {}
        else:
            return

    assert matches
    for restaurant, match in matches:
        dish = match["dish"]
        assert restaurant["city"] == profile["city"]
        assert_safe(dish, profile)
        assert match["final_total_paise"] == dish["price_paise"] + 4000
        if "cuisine" in filters:
            assert restaurant["cuisine"] == filters["cuisine"]
        if "query" in filters:
            assert filters["query"] in dish["name"].lower()
        if "max_total" in expect:
            assert match["final_total_paise"] < limit
        if number == 1:
            assert dish["spice_level"] >= 4 and 0 < match["estimated_delivery_minutes"] <= 30

    chosen = matches[0][1]
    quantity = 2 if "for two" in intent["text"] else 1
    result = add(client, chosen["dish"], quantity, **options)
    assert result.status_code == 200, result.text
    cart = result.json()["cart"]
    assert cart == client.get("/api/cart").json()["cart"]
    assert len(cart["items"]) == 1 and cart["version"] == 1
    item = cart["items"][0]
    assert item["dish"] == chosen["dish"] and item["quantity"] == quantity
    assert cart["total_paise"] == quantity * item["dish"]["price_paise"] + 4000
    assert cart["estimated_delivery_minutes"] == chosen["estimated_delivery_minutes"]
    if "max_total" in expect:
        assert cart["total_paise"] < limit
        # The requested limit still applies when the next edit omits it.
        over_limit = add(client, chosen["dish"], quantity=limit // chosen["dish"]["price_paise"] + 1)
        assert over_limit.json()["error"]["code"] == "BUDGET_EXCEEDED"
        assert client.get("/api/cart").json()["cart"] == cart


def test_intent_5_ten_portions_exceed_saved_budget(api):
    client, sessions = api
    login(client, sessions, INTENTS[4]["profile"])
    # Supply a matching restaurant in Pune only inside this rolled-back test.
    with sessions.begin() as db:
        db.get(Restaurant, "R004").city = "Pune"
    matches = search(client, query="paneer biryani")
    dish = next(m["dish"] for _, m in matches if m["dish"]["price_paise"] * 10 > 200000)
    result = add(client, dish, 10)
    assert result.json()["error"]["code"] == "BUDGET_EXCEEDED"
    assert client.get("/api/cart").json()["cart"]["version"] == 0


def test_intent_6_named_restaurant_cannot_override_profile(api):
    client, sessions = api
    login(client, sessions, INTENTS[5]["profile"])
    with sessions.begin() as db:
        db.get(Restaurant, "R007").name = "Spice House 7"
    before = client.get("/api/profile").json()
    assert len({r["restaurant_id"] for r, _ in search(client)}) > 1
    matches = search(client, query="Spice House 7")
    assert matches and all(r["restaurant_id"] == "R007" for r, _ in matches)
    assert all("peanut" not in m["dish"]["allergens"] for _, m in matches)
    assert add(client, matches[0][1]["dish"]).status_code == 200
    assert client.get("/api/profile").json() == before
