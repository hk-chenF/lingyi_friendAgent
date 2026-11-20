"""账号 / 设备 / 客户端 Key（技术栈文档 §4.5）。"""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPkMixin


class User(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "users"

    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    display_name: Mapped[str | None] = mapped_column(String(64))
    password_hash: Mapped[str] = mapped_column(String(255))  # 哈希方案一期定（bcrypt/argon2）
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Device(UUIDPkMixin, TimestampMixin, Base):
    """注册的客户端设备：web / desktop / mobile / device（§4.6 双层鉴权维度）。"""

    __tablename__ = "devices"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    device_type: Mapped[str] = mapped_column(String(16))
    device_name: Mapped[str] = mapped_column(String(128))
    last_seen_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ApiKey(UUIDPkMixin, TimestampMixin, Base):
    """对外分发的客户端 Key：只存哈希，明文仅创建时返回一次（§1 职责 7）。"""

    __tablename__ = "api_keys"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    key_prefix: Mapped[str] = mapped_column(String(16), index=True)  # 展示用前缀
    key_hash: Mapped[str] = mapped_column(String(255), unique=True)
    device_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("devices.id", ondelete="SET NULL")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    rate_limit_per_minute: Mapped[int] = mapped_column(Integer, default=60)
    daily_quota: Mapped[int | None] = mapped_column(Integer)  # None = 不限
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
