"""Authenticated cart endpoints; the token is the only source of user identity."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from .auth import get_current_user
from .db import get_db
from .models import User
from .mcp.contracts import AddToCartInput, ViewCartOutput
from .commerce.cart import CartService
from .commerce.errors import CommerceErrorResponse

router = APIRouter(prefix="/api/cart", tags=["cart"], responses={404: {"model": CommerceErrorResponse}})


@router.get("", response_model=ViewCartOutput)
def view_cart(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> ViewCartOutput:
    try:
        result = CartService(db).view(user.id)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


@router.post("/items", response_model=ViewCartOutput)
def update_cart(payload: AddToCartInput, user: User = Depends(get_current_user),
                db: Session = Depends(get_db)) -> ViewCartOutput:
    try:
        result = CartService(db).update(user.id, payload)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
