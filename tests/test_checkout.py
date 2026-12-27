"""Checkout previews and persisted confirmation validity."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from backend.auth import get_current_user
from backend.commerce.checkout import CheckoutService
from backend.commerce.errors import CommerceError
from backend.main import app
from backend.models import CheckoutConfirmation, Dish, Profile, Restaurant, UserAddress, Order
from test_cart import setup_cart, update

NOW = datetime(2026, 12, 25, 12, tzinfo=timezone.utc)


def service(db, now=NOW):
    return CheckoutService(db, clock=lambda: now)


def assert_code(expected, action):
    with pytest.raises(CommerceError) as error:
        action()
    assert error.value.error.code == expected


def preview(client):
    return client.post("/api/checkout/preview", json={})


def test_preview_persists_recalculated_snapshot_and_expiry(setup_cart):
    client, db, _, _ = setup_cart
    update(client, quantity=2)
    db.get(Dish, "D1").price_paise = 11000
    db.commit()
    response = preview(client)
    assert response.status_code == 200
    result = response.json()
    assert result["cart"]["total_paise"] == 26000
    assert result["cart"]["estimated_delivery_minutes"] == 10
    assert result["requires_extra_confirmation"] is False
    row = db.get(CheckoutConfirmation, result["confirmation_id"])
    assert row.user_id == "U1" and row.cart_version == 1
    assert row.expires_at - row.created_at == timedelta(minutes=10)
    assert row.snapshot["address"]["id"] == "A1"
    assert row.snapshot["profile"]["diet"] == "veg"
    assert row.consumed_at is None
    assert client.get("/api/cart").json()["cart"]["version"] == 1


def test_preview_empty_authentication_input_and_location(setup_cart):
    client, db, _, _ = setup_cart
    assert preview(client).json()["error"]["code"] == "CART_EMPTY"
    update(client)
    db.get(Profile, "U1").default_address_id = None
    db.commit()
    assert preview(client).json()["error"]["code"] == "LOCATION_REQUIRED"
    assert db.scalars(select(CheckoutConfirmation)).all() == []
    assert client.post("/api/checkout/preview", json={"user_id": "U2"}).status_code == 422
    app.dependency_overrides.pop(get_current_user)
    assert preview(client).status_code == 401


@pytest.mark.parametrize("model,key,field,value,code", [
    (Restaurant, "R1", "is_open", False, "RESTAURANT_CLOSED"),
    (Restaurant, "R1", "open_hours", "invalid", "RESTAURANT_CLOSED"),
    (Dish, "D1", "available", False, "DISH_UNAVAILABLE"),
    (Dish, "D1", "allergens", ["peanut"], "ALLERGEN_CONFLICT"),
    (Dish, "D1", "allergens", None, "SAFETY_DATA_MISSING"),
    (Dish, "D1", "veg_type", "egg", "DIET_CONFLICT"),
    (Dish, "D1", "restaurant_id", "R2", "DISH_RESTAURANT_MISMATCH"),
    (Profile, "U1", "default_budget_paise", 13999, "BUDGET_EXCEEDED"),
    (UserAddress, "A1", "latitude", None, "LOCATION_REQUIRED"),
    (UserAddress, "A1", "user_id", "U2", "LOCATION_REQUIRED"),
])
def test_preview_rejects_current_conflicts(setup_cart, model, key, field, value, code):
    client, db, _, _ = setup_cart
    update(client)
    if code == "ALLERGEN_CONFLICT":
        db.get(Profile, "U1").allergens = ["peanuts"]
    setattr(db.get(model, key), field, value)
    db.commit()
    response = preview(client)
    assert response.json()["error"]["code"] == code
    assert db.scalars(select(CheckoutConfirmation)).all() == []


@pytest.mark.parametrize("model,key,field,value", [
    (Dish, "D1", "price_paise", 11000),
    (Dish, "D1", "available", False),
    (Dish, "D1", "allergens", ["peanut"]),
    (Restaurant, "R1", "open_hours", "01:00-23:00"),
    (Profile, "U1", "diet", "jain"),
    (Profile, "U1", "default_budget_paise", 20000),
    (Profile, "U1", "allergens", ["soy"]),
    (Profile, "U1", "default_address_id", None),
    (UserAddress, "A1", "address_line", "New home"),
    (UserAddress, "A1", "longitude", 1),
])
def test_changed_checkout_state_invalidates_preview(setup_cart, model, key, field, value):
    client, db, _, _ = setup_cart
    update(client)
    checkout = service(db)
    confirmation = checkout.preview("U1")
    db.commit()
    setattr(db.get(model, key), field, value)
    db.commit()
    assert_code("CONFIRMATION_STALE", lambda: checkout.validate_confirmation("U1", confirmation.confirmation_id))
    db.rollback()


def test_cart_edit_and_fee_change_invalidate(setup_cart, monkeypatch):
    client, db, _, _ = setup_cart
    update(client)
    checkout = service(db)
    first = checkout.preview("U1")
    db.commit()
    update(client)  # Even an identical successful quantity edit advances version.
    assert_code("CONFIRMATION_STALE", lambda: checkout.validate_confirmation("U1", first.confirmation_id))
    db.rollback()
    second = checkout.preview("U1")
    db.commit()
    monkeypatch.setattr("backend.commerce.cart.DELIVERY_FEE_PAISE", 5000)
    assert_code("CONFIRMATION_STALE", lambda: checkout.validate_confirmation("U1", second.confirmation_id))
    db.rollback()


def test_expiry_ownership_consumption_and_rollback(setup_cart):
    client, db, _, _ = setup_cart
    update(client)
    checkout = service(db)
    result = checkout.preview("U1")
    db.commit()
    cid = result.confirmation_id
    assert service(db, NOW + timedelta(minutes=10) - timedelta(microseconds=1)).validate_confirmation("U1", cid)
    assert_code("CONFIRMATION_EXPIRED", lambda: service(db, NOW + timedelta(minutes=10)).validate_confirmation("U1", cid))
    assert_code("CONFIRMATION_INVALID", lambda: checkout.validate_confirmation("U2", cid))
    db.rollback()
    assert_code("CONFIRMATION_INVALID", lambda: checkout.validate_confirmation("U1", "missing"))
    checkout.consume_confirmation("U1", cid)
    db.rollback()
    assert checkout.validate_confirmation("U1", cid).consumed_at is None
    checkout.consume_confirmation("U1", cid)
    db.commit()
    assert_code("CONFIRMATION_ALREADY_USED", lambda: checkout.validate_confirmation("U1", cid))
    db.rollback()


@pytest.mark.parametrize("total,required", [(200000, False), (200001, True)])
def test_high_value_boundary(setup_cart, total, required):
    client, db, _, _ = setup_cart
    db.get(Dish, "D1").price_paise = total - 4000
    db.commit()
    update(client)
    checkout = service(db)
    result = checkout.preview("U1")
    db.commit()
    assert result.requires_extra_confirmation is required
    if required:
        assert_code("HIGH_VALUE_CONFIRMATION_REQUIRED",
            lambda: checkout.validate_confirmation("U1", result.confirmation_id))
    assert checkout.validate_confirmation("U1", result.confirmation_id, high_value_approved=True)


def test_closed_by_clock_after_preview_is_revalidated(setup_cart, monkeypatch):
    client, db, _, _ = setup_cart
    update(client)
    checkout = service(db)
    result = checkout.preview("U1")
    db.commit()
    monkeypatch.setattr("backend.commerce.cart.restaurant_is_open", lambda *args: False)
    assert_code("RESTAURANT_CLOSED", lambda: checkout.validate_confirmation("U1", result.confirmation_id))
    db.rollback()


def test_expiry_is_checked_after_loading_state(setup_cart):
    client, db, _, _ = setup_cart
    update(client)
    result = service(db).preview("U1")
    db.commit()
    times = iter([NOW + timedelta(minutes=9), NOW + timedelta(minutes=10)])
    checkout = CheckoutService(db, clock=lambda: next(times))
    assert_code("CONFIRMATION_EXPIRED", lambda: checkout.validate_confirmation("U1", result.confirmation_id))
    db.rollback()


def place(client, cid, key="checkout-001", **options):
    return client.post("/api/orders", json={
        "confirmation_id": cid, "idempotency_key": key, **options})


def test_placement_consumes_once_and_replays_only_until_expiry(setup_cart, monkeypatch):
    client, db, current, users = setup_cart
    now = NOW
    monkeypatch.setattr("backend.checkout_routes.CheckoutService",
                        lambda session: CheckoutService(session, clock=lambda: now))
    update(client, quantity=2)
    cid = preview(client).json()["confirmation_id"]
    other = preview(client).json()["confirmation_id"]
    current[0] = users[1]
    assert place(client, cid).json()["error"]["code"] == "CONFIRMATION_INVALID"
    current[0] = users[0]
    response = place(client, cid)
    assert response.status_code == 200
    order = response.json()["order"]
    assert order["total_paise"] == 24000 and order["status"] == "PLACED"
    assert order["items"][0]["quantity"] == 2
    cart = client.get("/api/cart").json()["cart"]
    assert cart["items"] == [] and cart["version"] == 2
    assert place(client, cid, "checkout-002").json()["error"]["code"] == "CONFIRMATION_ALREADY_USED"
    assert place(client, other, "checkout-003").json()["error"]["code"] == "CONFIRMATION_STALE"
    assert place(client, other).status_code == 409
    db.get(Dish, "D1").price_paise = 12000
    db.commit()
    now = NOW + timedelta(minutes=10) - timedelta(microseconds=1)
    assert place(client, cid).json() == response.json()
    now += timedelta(microseconds=1)
    assert place(client, cid).json()["error"]["code"] == "CONFIRMATION_EXPIRED"
    assert place(client, cid, "checkout-002").json()["error"]["code"] == "CONFIRMATION_EXPIRED"
    saved = db.scalars(select(Order)).one()
    assert saved.delivery_address["id"] == "A1"
    assert [event.status for event in saved.events] == ["PLACED"]


@pytest.mark.parametrize("total", [200000, 200001])
def test_placement_approval(setup_cart, total):
    client, db, _, _ = setup_cart
    db.get(Dish, "D1").price_paise = total - 4000
    db.commit()
    update(client)
    cid = preview(client).json()["confirmation_id"]
    response = place(client, cid)
    if total > 200000:
        assert response.json()["error"]["code"] == "HIGH_VALUE_CONFIRMATION_REQUIRED"
        assert place(client, cid, high_value_approved="true").status_code == 422
        assert db.get(CheckoutConfirmation, cid).consumed_at is None
        response = place(client, cid, high_value_approved=True)
    assert response.json()["order"]["total_paise"] == total


def test_placement_rollback_after_consumption(setup_cart, monkeypatch):
    client, db, _, _ = setup_cart
    update(client)
    cid = preview(client).json()["confirmation_id"]
    with monkeypatch.context() as patch:
        def fail_commit():
            raise RuntimeError("commit failed")
        patch.setattr(db, "commit", fail_commit)
        with pytest.raises(RuntimeError, match="commit failed"):
            place(client, cid)
    assert db.get(CheckoutConfirmation, cid).consumed_at is None
    assert db.scalars(select(Order)).all() == []
    assert client.get("/api/cart").json()["cart"]["version"] == 1
    assert place(client, cid).status_code == 200


def test_placement_rechecks_price_and_expiry(setup_cart):
    client, db, _, _ = setup_cart
    update(client)
    cid = preview(client).json()["confirmation_id"]
    db.get(Dish, "D1").price_paise += 1
    db.commit()
    assert place(client, cid).json()["error"]["code"] == "CONFIRMATION_STALE"
    expired = service(db, datetime.now(timezone.utc) - timedelta(minutes=11)).preview("U1")
    db.commit()
    assert place(client, expired.confirmation_id).json()["error"]["code"] == "CONFIRMATION_EXPIRED"
    assert db.scalars(select(Order)).all() == []
