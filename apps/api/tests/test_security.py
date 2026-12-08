import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.security import (
    InvalidTokenError,
    create_token,
    decode_token,
    generate_api_key,
    hash_api_key,
    hash_password,
    verify_password,
)

SETTINGS = Settings(_env_file=None, environment="test")


def test_password_hash_roundtrip_and_salting() -> None:
    first, second = hash_password("s3cret-pass"), hash_password("s3cret-pass")

    assert "s3cret-pass" not in first
    assert first != second  # random salt per hash
    assert verify_password("s3cret-pass", first)
    assert not verify_password("wrong-pass", first)
    assert not verify_password("s3cret-pass", "garbage")


def test_access_token_roundtrip() -> None:
    user_id = uuid.uuid4()

    token = create_token(user_id, "access", SETTINGS)

    assert decode_token(token, "access", SETTINGS) == user_id


def test_expired_token_is_rejected() -> None:
    issued = datetime.now(UTC) - timedelta(minutes=SETTINGS.access_token_ttl_minutes + 1)
    token = create_token(uuid.uuid4(), "access", SETTINGS, now=issued)

    with pytest.raises(InvalidTokenError, match="expired"):
        decode_token(token, "access", SETTINGS)


def test_token_type_is_enforced() -> None:
    refresh = create_token(uuid.uuid4(), "refresh", SETTINGS)

    with pytest.raises(InvalidTokenError):
        decode_token(refresh, "access", SETTINGS)


def test_token_signed_with_other_secret_is_rejected() -> None:
    other = Settings(_env_file=None, jwt_secret="another-secret-that-is-at-least-32-chars")
    token = create_token(uuid.uuid4(), "access", other)

    with pytest.raises(InvalidTokenError):
        decode_token(token, "access", SETTINGS)


def test_unsigned_alg_none_token_is_rejected() -> None:
    now = datetime.now(UTC)
    claims = {"sub": str(uuid.uuid4()), "type": "access", "iat": now, "exp": now + timedelta(1)}
    # "" (not None): with `cryptography` installed (pulled in by `mcp`) the stubs reject None.
    token = jwt.encode(claims, key="", algorithm="none")

    with pytest.raises(InvalidTokenError):
        decode_token(token, "access", SETTINGS)


def test_api_keys_are_random_and_hash_is_deterministic() -> None:
    key = generate_api_key()

    assert key.startswith("assay_")
    assert key != generate_api_key()
    assert hash_api_key(key) == hash_api_key(key)
    assert key not in hash_api_key(key)


def test_production_requires_real_jwt_secret() -> None:
    with pytest.raises(ValidationError, match="JWT_SECRET"):
        Settings(_env_file=None, environment="production")

    ok = Settings(_env_file=None, environment="production", jwt_secret="x" * 40)
    assert ok.environment == "production"
