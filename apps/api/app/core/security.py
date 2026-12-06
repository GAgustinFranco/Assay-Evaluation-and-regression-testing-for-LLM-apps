"""Password hashing, JWT issuing/verification and API-key generation.

Pure functions only (no DB, no FastAPI) so they are trivial to unit test.
"""

import base64
import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

import jwt

from app.core.config import Settings

TokenType = Literal["access", "refresh"]

# scrypt (stdlib) is a memory-hard KDF: slow to brute-force on GPUs. n=2**14, r=8 uses ~16 MiB.
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P, _SCRYPT_DKLEN = 2**14, 8, 1, 64
_SCRYPT_PREFIX = "scrypt"

API_KEY_PREFIX = "assay_"


class InvalidTokenError(Exception):
    """Raised for malformed, expired or wrong-type tokens."""


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii")


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=_SCRYPT_DKLEN, maxmem=64 * 2**20
    )


def hash_password(password: str) -> str:
    """Return a self-describing `scrypt$n$r$p$salt$digest` hash (params kept for re-tuning)."""
    salt = secrets.token_bytes(16)
    digest = _scrypt(password, salt, _SCRYPT_N, _SCRYPT_R, _SCRYPT_P)
    return "$".join(
        [_SCRYPT_PREFIX, str(_SCRYPT_N), str(_SCRYPT_R), str(_SCRYPT_P), _b64(salt), _b64(digest)]
    )


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt_b64, digest_b64 = stored.split("$")
    except ValueError:
        return False
    if scheme != _SCRYPT_PREFIX:
        return False
    salt = base64.urlsafe_b64decode(salt_b64)
    expected = base64.urlsafe_b64decode(digest_b64)
    actual = _scrypt(password, salt, int(n), int(r), int(p))
    # compare_digest takes constant time, so timing does not leak how many bytes matched.
    return hmac.compare_digest(actual, expected)


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    refresh_token: str
    expires_in: int  # access-token lifetime in seconds


def create_token(
    user_id: uuid.UUID, token_type: TokenType, settings: Settings, now: datetime | None = None
) -> str:
    """Sign a JWT. `now` is injectable so tests can mint already-expired tokens."""
    issued_at = now or datetime.now(UTC)
    ttl = (
        timedelta(minutes=settings.access_token_ttl_minutes)
        if token_type == "access"
        else timedelta(days=settings.refresh_token_ttl_days)
    )
    payload = {
        "sub": str(user_id),
        "type": token_type,
        "iat": issued_at,
        "exp": issued_at + ttl,
        "jti": uuid.uuid4().hex,  # unique id: two tokens minted in the same second still differ
    }
    return jwt.encode(
        payload, settings.jwt_secret.get_secret_value(), algorithm=settings.jwt_algorithm
    )


def create_token_pair(user_id: uuid.UUID, settings: Settings) -> TokenPair:
    return TokenPair(
        access_token=create_token(user_id, "access", settings),
        refresh_token=create_token(user_id, "refresh", settings),
        expires_in=settings.access_token_ttl_minutes * 60,
    )


def decode_token(token: str, expected_type: TokenType, settings: Settings) -> uuid.UUID:
    """Verify signature, expiry and type; return the user id (`sub`)."""
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            # Pin the algorithm list: never let the token header choose it ("alg=none" attacks).
            algorithms=[settings.jwt_algorithm],
            options={"require": ["exp", "iat", "sub", "type"]},
        )
    except jwt.PyJWTError as exc:  # covers ExpiredSignatureError, bad signature, malformed
        raise InvalidTokenError(str(exc)) from exc
    if payload.get("type") != expected_type:
        raise InvalidTokenError(f"expected a {expected_type} token")
    try:
        return uuid.UUID(payload["sub"])
    except ValueError as exc:
        raise InvalidTokenError("invalid subject") from exc


def generate_api_key() -> str:
    """Random 256-bit secret with a recognizable prefix (helps secret scanners)."""
    return API_KEY_PREFIX + secrets.token_urlsafe(32)


def hash_api_key(raw_key: str) -> str:
    """SHA-256 is enough here: unlike passwords, the key is high-entropy, so it can't be guessed.
    A fast, deterministic hash also lets us look the key up by its hash with an index."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
