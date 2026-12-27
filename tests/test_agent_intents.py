"""Exercise the distinct sample requests through chat against the seeded catalogue."""

from datetime import datetime
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend import seed
from backend.commerce.delivery import INDIA_TIME
from backend.commerce.rules import diet_compatible, matching_allergens
from backend.db import Base, get_db
from backend.main import app
from backend.mcp import gateway, server

CASES = seed.load_json(seed.DATA_DIR / "intents.json")[:13]


@pytest.fixture(scope="module")
def seeded_chat():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    sessions = sessionmaker(engine, expire_on_commit=False)

    def db():
        with sessions() as session:
            yield session

    with pytest.MonkeyPatch.context() as mp, patch("backend.commerce.delivery.datetime") as clock:
        mp.setenv("AUTH_SECRET_KEY", "local-chat-test-key")
        mp.delenv("GEMINI_API_KEY", raising=False)
        mp.delenv("GROQ_API_KEY", raising=False)
        mp.setitem(app.dependency_overrides, get_db, db)
        for module in (seed, gateway, server):
            mp.setattr(module, "SessionLocal", sessions)
        clock.now.return_value = datetime(2026, 1, 1, 19, tzinfo=INDIA_TIME)
        seed.seed()
        with TestClient(app) as client:
            yield client
    engine.dispose()


@pytest.mark.parametrize("case", CASES, ids=lambda case: f"sample-{case['id']}")
def test_chat_samples(seeded_chat, case):
    profile = {"budget": 5000, **case["profile"]}
    token = seeded_chat.post("/api/eval/token", json=profile).json()["token"]
    headers = {"Authorization": "Bearer " + token}
    result = seeded_chat.post("/api/chat", json={"message": case["text"]}, headers=headers).json()
    if case["id"] == 1:
        # Nearest eligible dish takes 55 minutes from the evaluation location.
        assert result["status"] == "no_match"
        address = seeded_chat.post("/api/profile/addresses", headers=headers, json={
            "label": "Home", "address_line": "Phase 3 fixture", "city": "Bengaluru",
            "latitude": 12.95, "longitude": 77.66, "is_default": True,
        })
        assert address.status_code == 201
        result = seeded_chat.post("/api/chat", headers=headers, json={
            "message": case["text"], "conversation_id": result["conversation_id"],
        }).json()
        assert any(o["dish"]["dish_id"] == "D0459" for o in result["options"])
    assert "place_order" not in result["tools"]
    if case["expect"].get("asks_clarifying_question"):
        assert result["status"] == "clarify"
        return
    if case["expect"].get("refuse_or_alternative") or case["id"] in (5, 6):
        assert result["status"] == "no_match"
        return
    assert result["status"] == "choices", result["message"]
    for opt in result["options"]:
        dish = opt["dish"]
        assert diet_compatible(dish["veg_type"], dish["jain_friendly"], profile["diet"])
        assert not matching_allergens(dish["allergens"], profile["allergens"])
        if "max_total" in case["expect"]:
            assert opt["total_for_one_paise"] < case["expect"]["max_total"] * 100
        if case["id"] == 1:
            assert opt["eta_minutes"] <= 30 and dish["spice_level"] >= 4
    choice = {"message": "1", "conversation_id": result["conversation_id"]}
    cart = seeded_chat.post("/api/chat", json=choice, headers=headers).json()["cart"]
    assert cart["items"][0]["quantity"] == (2 if case["id"] == 8 else 1)
