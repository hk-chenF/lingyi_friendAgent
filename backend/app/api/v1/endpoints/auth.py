"""鉴权端点（技术栈文档 §4.6）。"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user_id, get_db
from app.config import get_settings
from app.core.security import create_access_token, hash_password, verify_password
from app.models import User
from app.schemas import TokenResponse, UserOut, UserRegister

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def register(
    body: UserRegister, db: AsyncSession = Depends(get_db)
) -> UserOut:
    """注册：用户名唯一；密码只落哈希（app.core.security）。"""
    user = User(
        username=body.username,
        display_name=body.display_name or body.username,
        password_hash=hash_password(body.password),
    )
    db.add(user)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="用户名已被占用"
        ) from None
    return UserOut(id=user.id, username=user.username, display_name=user.display_name)


@router.post("/token", response_model=TokenResponse)
async def issue_token(
    form: OAuth2PasswordRequestForm = Depends(), db: AsyncSession = Depends(get_db)
) -> TokenResponse:
    """登录换取 JWT（用户层；OAuth2 表单，/docs 授权面板可直接用）。"""
    user = await db.scalar(select(User).where(User.username == form.username))
    if user is None or not user.is_active or not verify_password(
        form.password, user.password_hash
    ):
        # 用户不存在与密码错误返回同一文案，避免用户名枚举
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="用户名或密码错误"
        )
    settings = get_settings()
    return TokenResponse(
        access_token=create_access_token(str(user.id), settings),
        expires_in=settings.jwt_expire_minutes * 60,
    )


@router.get("/me", response_model=UserOut)
async def read_me(
    user_id: uuid.UUID = Depends(get_current_user_id), db: AsyncSession = Depends(get_db)
) -> UserOut:
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "用户不存在")
    return UserOut(id=user.id, username=user.username, display_name=user.display_name)
