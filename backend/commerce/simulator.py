"""Advance simulated deliveries using the persisted placement time and history."""

from datetime import datetime, timedelta
from time import sleep

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, lazyload

from ..db import SessionLocal
from ..mcp.contracts import OrderStatus as Status
from ..models import Order, OrderStatusEvent
from .checkout import as_utc, utc_now

# Demo offsets from placement, independent of the customer's quoted food ETA.
TRANSITIONS = {
    Status.PLACED: (Status.ACCEPTED, timedelta(seconds=30)),
    Status.ACCEPTED: (Status.PREPARING, timedelta(seconds=90)),
    Status.PREPARING: (Status.OUT_FOR_DELIVERY, timedelta(minutes=3)),
    Status.OUT_FOR_DELIVERY: (Status.DELIVERED, timedelta(minutes=5)),
}


def record_status(order: Order, status: Status, when: datetime) -> None:
    order.status = status.value
    order.events.append(OrderStatusEvent(
        sequence=order.events[-1].sequence + 1, status=status.value, occurred_at=when))


def advance(order: Order, now: datetime) -> None:
    """Caller holds the order lock. Recover every elapsed transition, even after downtime."""
    while order.status in TRANSITIONS:
        status, offset = TRANSITIONS[order.status]
        due = as_utc(order.created_at) + offset
        if now < due:
            break
        record_status(order, status, due)


def run_once(db: Session, now: datetime | None = None) -> int:
    """Process one batch. Other workers can skip orders already being updated."""
    now = as_utc(now or utc_now())
    due = or_(*(
        (Order.status == status) & (Order.created_at <= now - offset)
        for status, (_, offset) in TRANSITIONS.items()
    ))
    query = (select(Order).where(due).options(lazyload(Order.items))
             .order_by(Order.created_at, Order.id).limit(100)
             .with_for_update(skip_locked=True).execution_options(populate_existing=True))
    orders = db.scalars(query).all()
    for order in orders:
        advance(order, now)
    db.flush()
    return len(orders)


def main() -> None:
    while True:
        with SessionLocal.begin() as db:
            count = run_once(db)
        if count < 100:
            sleep(5)


if __name__ == "__main__":
    main()
