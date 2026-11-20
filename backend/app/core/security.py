"""JWT 签发与校验 + 密码哈希（用户层鉴权，技术栈文档 §3）。

密码哈希用标准库 PBKDF2-SHA256（OWASP 推荐参数），避免引入额外依赖；
方案封装在本模块单点，将来换 argon2 / bcrypt 只改这里。
存储格式：pbkdf2_sha256$<iterations>$<salt-hex>$<digest-hex>
"""

import hashlib
import hmac
import os
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt

from app.config import Settings

_PBKDF2_ITERATIONS = 600_000  # OWASP 对 PBKDF2-SHA256 的建议下限


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """恒定时间比较；格式不符（旧数据 / 篡改）一律返回 False。"""
    try:
        scheme, iterations, salt_hex, digest_hex = stored.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), bytes.fromhex(salt_hex), int(iterations)
        )
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


def generate_api_key() -> tuple[str, str, str]:
    """生成对外分发的客户端 API Key：返回 (明文, 前缀, sha256 哈希)。

    明文仅创建时返回一次；库里只存哈希（§1 职责 7）。
    """
    plaintext = f"ac_{secrets.token_urlsafe(32)}"
    return plaintext, plaintext[:10], hashlib.sha256(plaintext.encode()).hexdigest()


def create_access_token(subject: str, settings: Settings) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": subject,
        "iat": now,
        "exp": now + timedelta(minutes=settings.jwt_expire_minutes),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str, settings: Settings) -> dict[str, Any]:
    """校验并解码 JWT；失败抛 jwt.PyJWTError，由调用方转 401。"""
    return jwt.decode(
        token, settings.jwt_secret, algorithms=[settings.jwt_algorithm]
    )
