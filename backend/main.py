"""Twiggy Commerce API application entry point."""

import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from .commerce.errors import CommerceError, commerce_error_handler
from .auth_routes import router as auth_router
from .profile_routes import router as profile_router
from .eval_routes import router as eval_router
from .catalogue_routes import router as catalogue_router
from .cart_routes import router as cart_router
from .checkout_routes import router as checkout_router
from .order_routes import router as order_router


class HealthResponse(BaseModel):
    status: str
    service: str


app = FastAPI(
    title="Twiggy Commerce API",
    version="0.1.0",
    description="Commerce backend for Twiggy Genie.",
)

cors_origins = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ORIGINS",
        "http://127.0.0.1:5173,http://localhost:5173",
    ).split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_exception_handler(CommerceError, commerce_error_handler)

app.include_router(auth_router)
app.include_router(profile_router)
app.include_router(eval_router)
app.include_router(catalogue_router)
app.include_router(cart_router)
app.include_router(checkout_router)
app.include_router(order_router)


@app.get("/health", response_model=HealthResponse, tags=["system"])
async def health() -> HealthResponse:
    """Return a small readiness response for local checks and deployment probes."""

    return HealthResponse(status="ok", service="twiggy-commerce-api")

