"""Stable domain errors, independent of HTTP transport."""

import logging
from enum import StrEnum
from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class CommerceErrorCode(StrEnum):
    RESTAURANT_NOT_FOUND = "RESTAURANT_NOT_FOUND"
    DISH_NOT_FOUND = "DISH_NOT_FOUND"
    PROFILE_NOT_FOUND = "PROFILE_NOT_FOUND"
    LOCATION_REQUIRED = "LOCATION_REQUIRED"
    CITY_REQUIRED = "CITY_REQUIRED"
    DIET_CONFLICT = "DIET_CONFLICT"
    ALLERGEN_CONFLICT = "ALLERGEN_CONFLICT"
    SAFETY_DATA_MISSING = "SAFETY_DATA_MISSING"
    RESTAURANT_CLOSED = "RESTAURANT_CLOSED"
    DISH_UNAVAILABLE = "DISH_UNAVAILABLE"
    DISH_RESTAURANT_MISMATCH = "DISH_RESTAURANT_MISMATCH"
    MIXED_RESTAURANT_CART = "MIXED_RESTAURANT_CART"
    INVALID_QUANTITY = "INVALID_QUANTITY"
    BUDGET_EXCEEDED = "BUDGET_EXCEEDED"
    CART_EMPTY = "CART_EMPTY"
    CONFIRMATION_INVALID = "CONFIRMATION_INVALID"
    CONFIRMATION_EXPIRED = "CONFIRMATION_EXPIRED"
    CONFIRMATION_ALREADY_USED = "CONFIRMATION_ALREADY_USED"
    CONFIRMATION_STALE = "CONFIRMATION_STALE"
    HIGH_VALUE_CONFIRMATION_REQUIRED = "HIGH_VALUE_CONFIRMATION_REQUIRED"
    IDEMPOTENCY_CONFLICT = "IDEMPOTENCY_CONFLICT"
    ORDER_NOT_FOUND = "ORDER_NOT_FOUND"
    ORDER_CANNOT_BE_CANCELLED = "ORDER_CANNOT_BE_CANCELLED"


class CommerceErrorDetail(BaseModel):
    code: CommerceErrorCode
    message: str
    details: dict[str, object] = Field(default_factory=dict)


class CommerceErrorResponse(BaseModel):
    error: CommerceErrorDetail


class CommerceError(Exception):
    def __init__(self, code: CommerceErrorCode, message: str, *, status_code: int = 422,
                 details: dict[str, object] | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.error = CommerceErrorDetail(code=code, message=message, details=details or {})


async def commerce_error_handler(request: Request, exc: CommerceError) -> JSONResponse:
    logger.warning("event=commerce_rejected code=%s status=%d", exc.error.code, exc.status_code)
    return JSONResponse(status_code=exc.status_code,
                        content=CommerceErrorResponse(error=exc.error).model_dump(mode="json"))
