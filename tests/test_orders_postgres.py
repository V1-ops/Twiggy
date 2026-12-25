"""Race independent PostgreSQL transactions against one checkout preview."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import OperationalError

from backend.commerce.cart import CartService
from backend.commerce.checkout import CheckoutService
from backend.commerce.errors import CommerceError
from backend.db import SessionLocal
from backend.mcp.contracts import AddToCartInput, PlaceOrderInput
from backend.models import Cart, CheckoutConfirmation, Dish, Order, Profile, Restaurant, User, UserAddress


@pytest.fixture
def checkout_owner():
    user_id = str(uuid4())
    address_id = str(uuid4())
    suffix = uuid4().hex[:8]
    restaurant_id, dish_id = "R" + suffix, "D" + suffix
    try:
        with SessionLocal.begin() as db:
            db.add(User(id=user_id, email=f"orders-{user_id}@test.local", password_hash="unused"))
            db.add(Restaurant(id=restaurant_id, name="Test", city="Test", cuisine="Test",
                description="Test", latitude=0, longitude=0, rating=4,
                open_hours="00:00-00:00", is_open=True, price_band=1))
            db.flush()
            db.add(UserAddress(id=address_id, user_id=user_id, label="Home", address_line="Test",
                               city="Test", latitude=0, longitude=0, is_default=True))
            db.flush()
            db.add(Profile(user_id=user_id, diet="veg", allergens=[], default_address_id=address_id))
            db.add(Dish(id=dish_id, restaurant_id=restaurant_id, name="Rice", veg_type="veg",
                        jain_friendly=True, spice_level=1, allergens=[], price_paise=10000,
                        prep_minutes=10, rating=4, available=True))
            db.flush()
            CartService(db).update(user_id, AddToCartInput(
                restaurant_id=restaurant_id, dish_id=dish_id, quantity=1))
    except OperationalError:
        pytest.fail("PostgreSQL setup failed. Check connection and migration.", pytrace=False)
    try:
        with SessionLocal.begin() as db:
            confirmation_id = CheckoutService(db).preview(user_id).confirmation_id
        yield user_id, confirmation_id
    finally:
        with SessionLocal.begin() as db:
            db.execute(delete(User).where(User.id == user_id))
            db.execute(delete(Dish).where(Dish.id == dish_id))
            db.execute(delete(Restaurant).where(Restaurant.id == restaurant_id))


@pytest.mark.parametrize("same_key", [True, False])
def test_concurrent_placements(checkout_owner, same_key):
    user_id, cid = checkout_owner
    ready = Barrier(2, timeout=30)

    def place(key):
        try:
            with SessionLocal.begin() as db:
                db.connection()
                ready.wait()
                return CheckoutService(db).place_order(user_id, PlaceOrderInput(
                    confirmation_id=cid, idempotency_key=key)).order.order_id
        except CommerceError as exc:
            return exc.error.code.value

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(place, ["checkout-A", "checkout-A" if same_key else "checkout-B"]))
    with SessionLocal.begin() as db:
        order = db.scalars(select(Order).where(Order.user_id == user_id)).one()
        assert sorted(results) == sorted([order.id, order.id if same_key else "CONFIRMATION_ALREADY_USED"])
        assert order.total_paise == 14000 and len(order.items) == 1
        assert [event.status for event in order.events] == ["PLACED"]
        assert db.get(CheckoutConfirmation, cid).consumed_at is not None
        cart = db.scalar(select(Cart).where(Cart.user_id == user_id))
        assert not cart.items and cart.version == 2
