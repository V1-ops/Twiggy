"""Authenticated order history and cancellation."""

from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import get_current_user
from .commerce.errors import CommerceError, CommerceErrorCode, CommerceErrorResponse
from .commerce.orders import OrderService
from .commerce.checkout import order_response
from .mcp.contracts import Order as OrderSummary
from .models import Order
from .db import get_db
from .mcp.contracts import CancelOrderOutput, StrictModel, TrackOrderOutput
from .models import User

router = APIRouter(prefix="/api/orders", tags=["orders"],
                   responses={404: {"model": CommerceErrorResponse}})


class Cancellation(StrictModel):
    reason: str | None = Field(default=None, max_length=500)


@router.get("", response_model=list[OrderSummary])
def list_orders(user: User = Depends(get_current_user), db: Session = Depends(get_db),
                limit: int = Query(20, ge=1, le=50), offset: int = Query(0, ge=0)):
    orders = db.scalars(select(Order).where(Order.user_id == user.id)
                        .order_by(Order.created_at.desc(), Order.id.desc()).offset(offset).limit(limit))
    return [order_response(order) for order in orders]


@router.get("/{order_id}", response_model=TrackOrderOutput)
def track_order(order_id: str, user: User = Depends(get_current_user),
                db: Session = Depends(get_db)) -> TrackOrderOutput:
    result = OrderService(db).track_order(user.id, order_id)
    db.commit()
    return result


@router.post("/{order_id}/cancel", response_model=CancelOrderOutput,
             responses={409: {"model": CommerceErrorResponse}})
def cancel_order(order_id: str, payload: Cancellation | None = None,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)) -> CancelOrderOutput:
    try:
        result = OrderService(db).cancel_order(user.id, order_id)
    except CommerceError as exc:
        # A late request can discover elapsed transitions. Preserve those events.
        if exc.error.code == CommerceErrorCode.ORDER_CANNOT_BE_CANCELLED:
            db.commit()
        raise
    db.commit()
    return result
