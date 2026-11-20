"""JWT 签发 / 校验 / 密码哈希测试。"""

import jwt
import pytest

from app.config import Settings
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)


def test_jwt_roundtrip(settings: Settings) -> None:
    token = create_access_token("0192f0a2-0000-7000-8000-000000000000", settings)
    payload = decode_access_token(token, settings)
    assert payload["sub"] == "0192f0a2-0000-7000-8000-000000000000"
    assert "exp" in payload
    assert "iat" in payload


def test_jwt_bad_token_rejected(settings: Settings) -> None:
    with pytest.raises(jwt.PyJWTError):
        decode_access_token("not-a-token", settings)


def test_password_hash_roundtrip() -> None:
    stored = hash_password("s3cret-密码")
    assert stored.startswith("pbkdf2_sha256$")
    assert "s3cret-密码" not in stored
    assert verify_password("s3cret-密码", stored)


def test_password_hash_wrong_password() -> None:
    stored = hash_password("s3cret-密码")
    assert not verify_password("s3cret-密码x", stored)
    assert not verify_password("", stored)


def test_password_hash_salt_unique_per_call() -> None:
    assert hash_password("same") != hash_password("same")


def test_verify_password_malformed_stored() -> None:
    assert not verify_password("x", "")
    assert not verify_password("x", "not-a-hash")
    assert not verify_password("x", "bcrypt$1$abcd$ef01")
