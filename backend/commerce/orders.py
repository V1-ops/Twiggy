"""Owner-scoped tracking and cancellation. The caller owns the transaction."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..mcp.contracts import CancelOrderOutput, OrderStatus as Status, StatusEvent, TrackOrderOutput
from ..models import Order
from .checkout import as_utc, order_response, utc_now
from .errors import CommerceError, CommerceErrorCode as Code
from .simulator import advance, record_status


class OrderService:
    def __init__(self, db: Session):
        self.db = db

    def _current(self, user_id: str, order_id: str):
        order = self.db.scalar(select(Order).where(
            Order.id == order_id, Order.user_id == user_id
        ).with_for_update().execution_options(populate_existing=True))
        if order is None:
            raise CommerceError(Code.ORDER_NOT_FOUND, "Order not found", status_code=404)
        # Check time after acquiring the lock, including when a worker was busy.
        now = utc_now()
        advance(order, now)
        return order, now

    def track_order(self, user_id: str, order_id: str) -> TrackOrderOutput:
        order, _ = self._current(user_id, order_id)
        return TrackOrderOutput(order=order_response(order), status_history=[
            StatusEvent(status=event.status, timestamp=as_utc(event.occurred_at).isoformat())
            for event in order.events
        ])

    def cancel_order(self, user_id: str, order_id: str) -> CancelOrderOutput:
        order, now = self._current(user_id, order_id)
        if order.status in (Status.PLACED, Status.ACCEPTED):
            record_status(order, Status.CANCELLED, now)
        elif order.status != Status.CANCELLED:
            raise CommerceError(Code.ORDER_CANNOT_BE_CANCELLED,
                                "Preparation has already started", status_code=409)
        return CancelOrderOutput(order_id=order.id,
                                 cancelled_at=as_utc(order.events[-1].occurred_at).isoformat())
