"""Password hashing (argon2) and JWT access tokens."""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fleet_api.models import Role

JWT_ALGORITHM = "HS256"
GENERATED_PASSWORD_BYTES = 12
MIN_SECRET_BYTES = 32  # RFC 7518 3.2: HS256 key >= 256 bits

_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def generate_password() -> str:
    return secrets.token_urlsafe(GENERATED_PASSWORD_BYTES)


@dataclass(frozen=True)
class Principal:
    username: str
    role: Role

    def allows(self, required: Role) -> bool:
        return self.role.allows(required)


class TokenError(Exception):
    pass


class TokenService:
    def __init__(self, secret: str, expiry_s: int) -> None:
        if len(secret.encode("utf-8")) < MIN_SECRET_BYTES:
            raise ValueError(f"JWT secret must be at least {MIN_SECRET_BYTES} bytes")
        self._secret = secret
        self.expiry_s = expiry_s

    def issue(self, principal: Principal, now: float | None = None) -> str:
        issued = int(now if now is not None else time.time())
        claims = {
            "sub": principal.username,
            "role": principal.role.value,
            "iat": issued,
            "exp": issued + self.expiry_s,
        }
        return jwt.encode(claims, self._secret, algorithm=JWT_ALGORITHM)

    def verify(self, token: str) -> Principal:
        try:
            claims = jwt.decode(
                token, self._secret, algorithms=[JWT_ALGORITHM], options={"require": ["exp", "sub"]}
            )
            return Principal(username=str(claims["sub"]), role=Role(claims["role"]))
        except (jwt.PyJWTError, KeyError, ValueError) as exc:
            raise TokenError(str(exc)) from exc
