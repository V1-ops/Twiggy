"""Run the checkout migration and check constraints against the ORM schema."""

import importlib.util
import os
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, insert
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session
from backend.commerce.cart import CartService
from backend.commerce.checkout import CheckoutService
from backend.commerce.orders import OrderService
from backend.commerce.simulator import run_once
from backend.mcp.contracts import AddToCartInput, PlaceOrderInput
from backend.db import Base, engine as postgres_engine
from backend.models import User, Profile, Restaurant, Dish, UserAddress

NEW_TABLES = {"checkout_confirmations", "orders", "order_items", "order_status_events"}


def migration_roundtrip(connection):
    old_tables = [t for t in Base.metadata.sorted_tables if t.name not in NEW_TABLES]
    Base.metadata.create_all(connection, tables=old_tables)
    connection.execute(insert(User).values(id="migration-user", email="migration@test.local", password_hash="unused"))
    path = Path(__file__).resolve().parents[1] / "migrations/versions/6e813a4d920b_checkout_order_tables.py"
    spec = importlib.util.spec_from_file_location("checkout_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    migration.op = Operations(MigrationContext.configure(connection))
    migration.upgrade()
    inspector = inspect(connection)
    for name in NEW_TABLES:
        table = Base.metadata.tables[name]
        actual = inspector.get_columns(name)
        assert {col["name"] for col in actual} == set(table.columns.keys())
        for col in actual:
            assert col["nullable"] == table.c[col["name"]].nullable
            assert str(col["type"].compile(dialect=connection.dialect)) == str(table.c[col["name"]].type.compile(dialect=connection.dialect))
        assert set(inspector.get_pk_constraint(name)["constrained_columns"]) == {c.name for c in table.primary_key}
        assert {c["name"] for c in inspector.get_check_constraints(name)} == {
            c.name for c in table.constraints if c.__class__.__name__ == "CheckConstraint"}
        assert {tuple(c["column_names"]) for c in inspector.get_unique_constraints(name)} == {
            tuple(c.name for c in constraint.columns) for constraint in table.constraints
            if constraint.__class__.__name__ == "UniqueConstraint"}
        assert {(tuple(f["constrained_columns"]), f["referred_table"], tuple(f["referred_columns"]),
                 f["options"].get("ondelete")) for f in inspector.get_foreign_keys(name)} == {
            ((f.parent.name,), f.column.table.name, (f.column.name,), f.ondelete) for f in table.foreign_keys}

    orders = Base.metadata.tables["orders"]
    value = dict(id="O1", user_id="migration-user", idempotency_key="request-001",
        request_snapshot={}, restaurant_id="R1", delivery_address={},
        subtotal_paise=10000, delivery_fee_paise=4000, other_fees_paise=0,
        total_paise=14000, estimated_delivery_minutes=10, status="PLACED")
    connection.execute(insert(orders).values(**value))
    for changes in [{"id": "O2"},
        {"id": "O2", "idempotency_key": "another", "total_paise": 100},
        {"id": "O2", "idempotency_key": "another", "status": "UNKNOWN"}]:
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(insert(orders).values(**(value | changes)))
    items = Base.metadata.tables["order_items"]
    for quantity, total in [(0, 0), (21, 210000), (1, 9999)]:
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(insert(items).values(order_id="O1", dish_id="D1",
                dish_snapshot={}, quantity=quantity, unit_price_paise=10000, line_total_paise=total))
    connection.execute(orders.delete().where(orders.c.id == "O1"))
    # Exercise row locks, JSON snapshots and UTC expiry on the actual migrated tables.
    with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
        db.add(Restaurant(id="R1", name="Test", city="Test", cuisine="Test",
            description="Untrusted display text", latitude=0, longitude=0, rating=4,
            open_hours="00:00-00:00", is_open=True, price_band=1))
        db.add(UserAddress(id="A1", user_id="migration-user", label="Home", address_line="Home",
            city="Test", latitude=0, longitude=0, is_default=True))
        db.flush()
        db.add(Profile(user_id="migration-user", diet="veg", allergens=[], default_address_id="A1"))
        db.add(Dish(id="D1", restaurant_id="R1", name="Rice", veg_type="veg", jain_friendly=True,
            spice_level=1, allergens=[], price_paise=10000, prep_minutes=10, rating=4, available=True))
        db.flush()
        CartService(db).update("migration-user", AddToCartInput(restaurant_id="R1", dish_id="D1", quantity=1))
        db.commit()
        checkout = CheckoutService(db)
        preview = checkout.preview("migration-user")
        db.commit()
        db.expire_all()
        request = PlaceOrderInput(confirmation_id=preview.confirmation_id, idempotency_key="migration-checkout")
        placed = checkout.place_order("migration-user", request)
        assert placed.order.total_paise == 14000
        db.commit()
        assert checkout.place_order("migration-user", request) == placed
        assert not CartService(db).view("migration-user").cart.items
        db.commit()
        delivered = datetime.fromisoformat(placed.order.created_at) + timedelta(minutes=5)
        assert run_once(db, delivered) == 1
        db.commit()
        history = OrderService(db).track_order("migration-user", placed.order.order_id)
        assert history.order.status == "DELIVERED"
        assert [event.status for event in history.status_history] == [
            "PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
        assert checkout.place_order("migration-user", request) == placed
        db.commit()
    migration.downgrade()
    assert not NEW_TABLES.intersection(inspect(connection).get_table_names())
    assert connection.execute(User.__table__.select()).scalar_one() == "migration-user"
    migration.upgrade()
    assert NEW_TABLES.issubset(inspect(connection).get_table_names())


def test_checkout_migration_roundtrip_sqlite():
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        migration_roundtrip(connection)
    engine.dispose()


@pytest.mark.skipif(os.getenv("RUN_POSTGRES_CHECKOUT") != "1", reason="Opt-in PostgreSQL schema integration test")
def test_checkout_migration_roundtrip_postgres():
    schema = "checkout_test_" + uuid4().hex
    try:
        connection = postgres_engine.connect()
    except OperationalError:
        pytest.fail("PostgreSQL connection failed. Check network access and database configuration.", pytrace=False)
    with connection:
        transaction = connection.begin()
        try:
            connection.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
            connection.exec_driver_sql(f'SET LOCAL search_path TO "{schema}"')
            migration_roundtrip(connection)
        finally:
            transaction.rollback()
