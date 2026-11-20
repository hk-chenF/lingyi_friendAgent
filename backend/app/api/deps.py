"""通用 FastAPI 依赖（技术栈文档 §4.6 双层鉴权：用户 JWT + 客户端 API Key）。"""

import uuid

import jwt
from fastapi import Depends, Header, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.core.security import decode_access_token
from app.db.session import get_db

# tokenUrl 对应 POST /api/v1/auth/token，供 /docs 授权面板使用
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/token")


async def get_current_user_id(
    token: str = Depends(oauth2_scheme),
    settings: Settings = Depends(get_settings),
) -> uuid.UUID:
    """用户层：校验 JWT，返回用户 id。"""
    try:
        payload = decode_access_token(token, settings)
    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="无效的访问令牌",
            headers={"WWW-Authenticate": "Bearer"},
        ) from None
    subject = payload.get("sub")
    try:
        return uuid.UUID(subject)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="令牌缺少有效的 sub"
        ) from None


async def get_api_key_id(
    x_api_key: str = Header(alias="x-api-key"),
    db: AsyncSession = Depends(get_db),
) -> uuid.UUID:
    """客户端层：校验对外分发的 API Key，区分 Web / 桌面 / 移动 / 设备（§4.6）。"""
    # TODO(一期): key_hash 比对 + is_active / 配额 / 过期检查，限流以此为维度
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="API Key 校验未实现：骨架阶段占位",
    )
