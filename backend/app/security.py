"""Password hashing and signed tokens for the admin panel."""
import datetime as dt
import hashlib
import logging
import secrets
from functools import lru_cache

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.config import get_settings
from app.models import User

log = logging.getLogger("namaz.security")

_hasher = PasswordHasher()
# Verified against when the account does not exist, so response time does not reveal which emails are real.
DUMMY_HASH = _hasher.hash("not-a-real-password")


class InvalidToken(Exception):
    """The token is missing, malformed, expired, of the wrong kind, or no longer matches the account."""


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


@lru_cache
def _secret() -> str:
    configured = get_settings().jwt_secret
    if configured:
        return configured
    log.warning("JWT_SECRET is not set: using a random secret, so every admin login ends when the API restarts.")
    return secrets.token_urlsafe(48)


def _fingerprint(user: User) -> str:
    """Changes whenever the password changes, which invalidates every token issued before it."""
    return hashlib.sha256(user.password_hash.encode()).hexdigest()[:16]


def create_token(user: User, kind: str, ttl: dt.timedelta) -> str:
    now = dt.datetime.now(dt.timezone.utc)
    claims = {"sub": str(user.id), "typ": kind, "iat": now, "exp": now + ttl, "pwf": _fingerprint(user)}
    return jwt.encode(claims, _secret(), algorithm="HS256")


def read_token(token: str, kind: str) -> tuple[int, str]:
    """Returns (user id, password fingerprint) for a valid token of the given kind."""
    try:
        claims = jwt.decode(token, _secret(), algorithms=["HS256"], options={"require": ["exp", "sub", "typ"]})
        if claims["typ"] != kind:
            raise InvalidToken
        return int(claims["sub"]), str(claims.get("pwf", ""))
    except (jwt.PyJWTError, ValueError, KeyError):
        raise InvalidToken from None


def fingerprint_matches(user: User, fingerprint: str) -> bool:
    return secrets.compare_digest(_fingerprint(user), fingerprint)
