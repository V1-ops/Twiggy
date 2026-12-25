"""Authenticated checkout preview and order placement."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from .auth import get_current_user
from .db import get_db
from .models import User
from .mcp.contracts import PreviewOrderInput, PreviewOrderOutput, PlaceOrderInput, PlaceOrderOutput
from .commerce.checkout import CheckoutService
from .commerce.errors import CommerceErrorResponse

router = APIRouter(prefix="/api", tags=["checkout"],
    responses={404: {"model": CommerceErrorResponse}, 422: {"model": CommerceErrorResponse}})


@router.post("/checkout/preview", response_model=PreviewOrderOutput)
def preview_order(payload: PreviewOrderInput, user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)) -> PreviewOrderOutput:
    try:
        result = CheckoutService(db).preview(user.id)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


@router.post("/orders", response_model=PlaceOrderOutput, responses={409: {"model": CommerceErrorResponse}})
def place_order(payload: PlaceOrderInput, user: User = Depends(get_current_user),
                db: Session = Depends(get_db)) -> PlaceOrderOutput:
    try:
        result = CheckoutService(db).place_order(user.id, payload)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
