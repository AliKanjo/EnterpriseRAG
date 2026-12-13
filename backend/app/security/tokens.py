"""Signed login tokens (JWT, HS256)."""

import logging
import secrets
from datetime import datetime, timedelta, timezone
from functools import lru_cache

import jwt

from app.config import get_settings

log = logging.getLogger(__name__)
ALGORITHM = "HS256"


class TokenError(Exception):
    pass


@lru_cache
def _secret() -> str:
    settings = get_settings()
    if len(settings.jwt_secret) >= 32:
        return settings.jwt_secret
    if settings.environment == "development":
        log.warning("JWT_SECRET is missing or short: using a temporary secret; logins end when the app restarts.")
        return secrets.token_urlsafe(48)
    raise RuntimeError("JWT_SECRET must be set to at least 32 characters outside development.")


def create_access_token(user_id: int) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "iat": now,
        "exp": now + timedelta(minutes=get_settings().access_token_minutes),
        "type": "access",
    }
    return jwt.encode(payload, _secret(), algorithm=ALGORITHM)


def user_id_from_token(token: str) -> int:
    try:
        payload = jwt.decode(token, _secret(), algorithms=[ALGORITHM], options={"require": ["exp", "sub"]})
    except jwt.PyJWTError as exc:
        raise TokenError("Invalid or expired token.") from exc
    if payload.get("type") != "access":
        raise TokenError("Wrong token type.")
    try:
        return int(payload["sub"])
    except (TypeError, ValueError) as exc:
        raise TokenError("Invalid token subject.") from exc
