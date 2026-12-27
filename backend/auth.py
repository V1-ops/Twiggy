"""Password hashing and signed bearer-token authentication."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from typing import Any
from uuid import uuid4

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import get_db
from .models import User

bearer_scheme = HTTPBearer(auto_error=False)
logger = logging.getLogger(__name__)
PASSWORD_PREFIX = "scrypt"
TOKEN_TTL_SECONDS = 24 * 60 * 60


def _secret_key() -> bytes:
    value = os.getenv("AUTH_SECRET_KEY")
    if not value or value.startswith("replace-with-"):
        raise RuntimeError("AUTH_SECRET_KEY must be set to a long random value")
    return value.encode("utf-8")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1)
    return f"{PASSWORD_PREFIX}${base64.urlsafe_b64encode(salt).decode()}${base64.urlsafe_b64encode(digest).decode()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        prefix, salt_text, digest_text = encoded.split("$", 2)
        if prefix != PASSWORD_PREFIX:
            return False
        salt = base64.urlsafe_b64decode(salt_text.encode())
        expected = base64.urlsafe_b64decode(digest_text.encode())
        actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1)
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def create_access_token(user_id: str, *, token_type: str = "access", expires_in: int = TOKEN_TTL_SECONDS) -> str:
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {"sub": user_id, "type": token_type, "iat": now, "exp": now + expires_in}
    header_part = _b64(json.dumps(header, separators=(",", ":")).encode())
    payload_part = _b64(json.dumps(payload, separators=(",", ":")).encode())
    signing_input = f"{header_part}.{payload_part}".encode("ascii")
    signature = hmac.new(_secret_key(), signing_input, hashlib.sha256).digest()
    return f"{header_part}.{payload_part}.{_b64(signature)}"


def decode_access_token(token: str, *, expected_type: str | None = None) -> dict[str, Any]:
    try:
        header_part, payload_part, signature_part = token.split(".")
        signing_input = f"{header_part}.{payload_part}".encode("ascii")
        expected_signature = hmac.new(_secret_key(), signing_input, hashlib.sha256).digest()
        if not hmac.compare_digest(_unb64(signature_part), expected_signature):
            raise ValueError("invalid signature")
        header = json.loads(_unb64(header_part))
        payload = json.loads(_unb64(payload_part))
        if header.get("alg") != "HS256" or header.get("typ") != "JWT":
            raise ValueError("invalid token header")
        if not isinstance(payload.get("sub"), str) or not payload["sub"]:
            raise ValueError("token subject is missing")
        if int(payload.get("exp", 0)) <= int(time.time()):
            logger.debug("event=jwt_validation_failed reason=expired")
            raise ValueError("token has expired")
        if expected_type is not None and payload.get("type") != expected_type:
            raise ValueError("wrong token type")
        return payload
    except (ValueError, TypeError, KeyError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        logger.warning("event=auth_rejected reason=invalid_access_token")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired access token") from exc


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        logger.warning("event=auth_rejected reason=missing_bearer_token")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Bearer token required")
    claims = decode_access_token(credentials.credentials, expected_type="access")
    user = db.scalar(select(User).where(User.id == claims["sub"]))
    if user is None:
        logger.warning("event=auth_rejected reason=unknown_user")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User no longer exists")
    return user


def new_user_id() -> str:
    return str(uuid4())
