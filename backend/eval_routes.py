"""Evaluation-user token endpoint."""

from __future__ import annotations

import secrets
from uuid import uuid4

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from .auth import create_access_token, hash_password
from .mcp.contracts import Diet
from .db import get_db
from .models import Profile, User

router = APIRouter(prefix="/api/eval", tags=["evaluation"])


class EvaluationProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    diet: Diet
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(min_length=1, max_length=100)
    budget: int = Field(ge=0)

    @field_validator("allergens")
    @classmethod
    def normalize_allergens(cls, values: list[str]) -> list[str]:
        return sorted({value.strip().lower() for value in values if value.strip()})


class EvaluationTokenResponse(BaseModel):
    token: str


@router.post("/token", response_model=EvaluationTokenResponse)
def create_evaluation_token(payload: EvaluationProfile, db: Session = Depends(get_db)) -> EvaluationTokenResponse:
    user_id = str(uuid4())
    user = User(
        id=user_id,
        email=f"eval-{user_id}@evaluation.local",
        password_hash=hash_password(secrets.token_urlsafe(32)),
    )
    user.profile = Profile(
        user_id=user_id,
        city=payload.city,
        diet=payload.diet.value,
        allergens=payload.allergens,
        default_budget_paise=payload.budget * 100,
    )
    token = create_access_token(user_id, token_type="access")
    db.add(user)
    db.commit()
    return EvaluationTokenResponse(token=token)
