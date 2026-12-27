"""Authenticated profile and saved-address endpoints."""

from __future__ import annotations

from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .auth import get_current_user
from .mcp.contracts import Diet
from .db import get_db
from .commerce.rules import normalize_allergens
from .commerce.money import rupees_to_paise
from .models import Profile, User, UserAddress

router = APIRouter(prefix="/api/profile", tags=["profiles"])



class AddressCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    label: str = Field(min_length=1, max_length=50)
    address_line: str = Field(min_length=1, max_length=1000)
    city: str = Field(min_length=1, max_length=100)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    is_default: bool = False


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    city: str | None = Field(default=None, min_length=1, max_length=100)
    diet: Diet | None = None
    allergens: list[str] | None = None
    budget: int | None = Field(default=None, ge=0)
    default_address_id: str | None = None

    @field_validator("allergens")
    @classmethod
    def clean_allergens(cls, values: list[str] | None) -> list[str] | None:
        return None if values is None else normalize_allergens(values)


class AddressResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    label: str
    address_line: str
    city: str
    latitude: float | None
    longitude: float | None
    is_default: bool


class ProfileResponse(BaseModel):
    user_id: str
    email: str
    city: str | None
    diet: Diet
    allergens: list[str]
    budget: int | None
    budget_paise: int | None
    default_address_id: str | None
    addresses: list[AddressResponse]


def _profile_response(user: User, profile: Profile, addresses: list[UserAddress]) -> ProfileResponse:
    return ProfileResponse(
        user_id=user.id,
        email=user.email,
        city=profile.city,
        diet=Diet(profile.diet),
        allergens=profile.allergens or [],
        budget=None if profile.default_budget_paise is None else profile.default_budget_paise // 100,
        budget_paise=profile.default_budget_paise,
        default_address_id=profile.default_address_id,
        addresses=[AddressResponse.model_validate(address, from_attributes=True) for address in addresses],
    )


def _get_profile(db: Session, user_id: str) -> Profile:
    profile = db.get(Profile, user_id)
    if profile is None:
        profile = Profile(user_id=user_id, diet=Diet.VEG.value, allergens=[])
        db.add(profile)
        db.flush()
    return profile


def _get_owned_address(db: Session, user_id: str, address_id: str) -> UserAddress:
    address = db.scalar(select(UserAddress).where(UserAddress.id == address_id, UserAddress.user_id == user_id))
    if address is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Address not found")
    return address


@router.get("", response_model=ProfileResponse)
def read_profile(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> ProfileResponse:
    profile = _get_profile(db, user.id)
    addresses = list(db.scalars(select(UserAddress).where(UserAddress.user_id == user.id).order_by(UserAddress.created_at)))
    db.commit()
    return _profile_response(user, profile, addresses)


@router.patch("", response_model=ProfileResponse)
def update_profile(payload: ProfileUpdate, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> ProfileResponse:
    profile = _get_profile(db, user.id)
    changes = payload.model_dump(exclude_unset=True)
    if "default_address_id" in changes and changes["default_address_id"] is not None:
        _get_owned_address(db, user.id, changes["default_address_id"])
    if "city" in changes:
        profile.city = changes["city"]
    if "diet" in changes and changes["diet"] is not None:
        profile.diet = changes["diet"].value
    if "allergens" in changes and changes["allergens"] is not None:
        profile.allergens = changes["allergens"]
    if "budget" in changes:
        profile.default_budget_paise = None if changes["budget"] is None else rupees_to_paise(changes["budget"])
    if "default_address_id" in changes:
        profile.default_address_id = changes["default_address_id"]
    db.commit()
    addresses = list(db.scalars(select(UserAddress).where(UserAddress.user_id == user.id).order_by(UserAddress.created_at)))
    return _profile_response(user, profile, addresses)


@router.post("/addresses", response_model=AddressResponse, status_code=status.HTTP_201_CREATED)
def create_address(payload: AddressCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> AddressResponse:
    has_addresses = db.scalar(select(UserAddress.id).where(UserAddress.user_id == user.id).limit(1)) is not None
    address = UserAddress(id=str(uuid4()), user_id=user.id, **payload.model_dump())
    if payload.is_default or not has_addresses:
        db.execute(update(UserAddress).where(UserAddress.user_id == user.id).values(is_default=False))
        address.is_default = True
        profile = _get_profile(db, user.id)
        profile.default_address_id = address.id
        if not profile.city:
            profile.city = address.city
    db.add(address)
    db.commit()
    db.refresh(address)
    return AddressResponse.model_validate(address, from_attributes=True)


@router.get("/addresses", response_model=list[AddressResponse])
def list_addresses(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[AddressResponse]:
    addresses = db.scalars(select(UserAddress).where(UserAddress.user_id == user.id).order_by(UserAddress.created_at))
    return [AddressResponse.model_validate(address, from_attributes=True) for address in addresses]


@router.post("/addresses/{address_id}/default", response_model=AddressResponse)
def set_default_address(address_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> AddressResponse:
    address = _get_owned_address(db, user.id, address_id)
    db.execute(update(UserAddress).where(UserAddress.user_id == user.id).values(is_default=False))
    address.is_default = True
    profile = _get_profile(db, user.id)
    profile.default_address_id = address.id
    db.commit()
    db.refresh(address)
    return AddressResponse.model_validate(address, from_attributes=True)
