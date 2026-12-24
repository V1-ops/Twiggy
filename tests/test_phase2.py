"""Phase 2 authentication, profile, evaluation, and seed verification."""

from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from backend.auth import create_access_token, decode_access_token, hash_password, verify_password
from backend.db import SessionLocal
from backend.main import app
from backend.models import Dish, Restaurant, User


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(app)


def signup(client: TestClient, email: str, password: str = "StrongPassword123") -> dict:
    response = client.post("/api/auth/signup", json={"email": email, "password": password})
    assert response.status_code == 201, response.text
    return response.json()


def delete_users(user_ids: list[str]) -> None:
    with SessionLocal.begin() as db:
        db.execute(delete(User).where(User.id.in_(user_ids)))


def test_password_hashing_and_tokens(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTH_SECRET_KEY", "test-secret-key-that-is-long-enough")
    password_hash = hash_password("StrongPassword123")
    assert password_hash != "StrongPassword123"
    assert verify_password("StrongPassword123", password_hash)
    assert not verify_password("wrong-password", password_hash)
    token = create_access_token("user-1")
    assert decode_access_token(token)["sub"] == "user-1"


def test_signup_login_and_profile_isolation(client: TestClient) -> None:
    first_email = f"phase2-{uuid4()}@example.com"
    second_email = f"phase2-{uuid4()}@example.com"
    user_ids: list[str] = []
    try:
        first = signup(client, first_email)
        second = signup(client, second_email)
        user_ids.extend([first["user_id"], second["user_id"]])

        login = client.post("/api/auth/login", json={"email": first_email, "password": "StrongPassword123"})
        assert login.status_code == 200
        first_token = login.json()["token"]
        second_token = second["token"]

        first_profile = client.get("/api/profile", headers={"Authorization": f"Bearer {first_token}"})
        second_profile = client.get("/api/profile", headers={"Authorization": f"Bearer {second_token}"})
        assert first_profile.status_code == second_profile.status_code == 200
        assert first_profile.json()["user_id"] != second_profile.json()["user_id"]

        updated = client.patch(
            "/api/profile",
            headers={"Authorization": f"Bearer {first_token}"},
            json={"city": "Bengaluru", "diet": "jain", "allergens": ["Peanut"], "budget": 500},
        )
        assert updated.status_code == 200
        assert updated.json()["city"] == "Bengaluru"
        assert updated.json()["budget_paise"] == 50000
        assert updated.json()["allergens"] == ["peanut"]
        assert updated.json()["diet"] == "jain"

        address = client.post(
            "/api/profile/addresses",
            headers={"Authorization": f"Bearer {first_token}"},
            json={"label": "Home", "address_line": "Test address", "city": "Bengaluru", "is_default": True},
        )
        assert address.status_code == 201
        address_id = address.json()["id"]
        forbidden = client.post(
            f"/api/profile/addresses/{address_id}/default",
            headers={"Authorization": f"Bearer {second_token}"},
        )
        assert forbidden.status_code == 404
    finally:
        delete_users(user_ids)


def test_evaluation_tokens_create_isolated_profiles(client: TestClient) -> None:
    payload = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}
    first = client.post("/api/eval/token", json=payload)
    second = client.post("/api/eval/token", json=payload)
    assert first.status_code == second.status_code == 200
    first_token = first.json()["token"]
    second_token = second.json()["token"]
    first_profile = client.get("/api/profile", headers={"Authorization": f"Bearer {first_token}"})
    second_profile = client.get("/api/profile", headers={"Authorization": f"Bearer {second_token}"})
    first_id = first_profile.json()["user_id"]
    second_id = second_profile.json()["user_id"]
    try:
        assert first_id != second_id
        assert first_profile.json()["budget_paise"] == 50000
        assert first_profile.json()["city"] == "Bengaluru"
    finally:
        delete_users([first_id, second_id])


def test_evaluation_accepts_all_supported_diets(client: TestClient) -> None:
    user_ids: list[str] = []
    try:
        for diet in ("veg", "jain", "eggetarian", "nonveg"):
            response = client.post(
                "/api/eval/token",
                json={"diet": diet, "allergens": [], "city": "Bengaluru", "budget": 500},
            )
            assert response.status_code == 200, response.text
            profile = client.get(
                "/api/profile",
                headers={"Authorization": f"Bearer {response.json()['token']}"},
            )
            assert profile.status_code == 200
            user_ids.append(profile.json()["user_id"])
            assert profile.json()["diet"] == diet
    finally:
        delete_users(user_ids)


def test_seeded_catalogue_counts_and_known_ids() -> None:
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Restaurant)) == 120
        assert db.scalar(select(func.count()).select_from(Dish)) == 3000
        assert db.get(Restaurant, "R001") is not None
        assert db.get(Dish, "D0001") is not None
        dish_counts = db.execute(select(Dish.restaurant_id, func.count()).group_by(Dish.restaurant_id)).all()
        assert len(dish_counts) == 120
        assert {count for _, count in dish_counts} == {25}
