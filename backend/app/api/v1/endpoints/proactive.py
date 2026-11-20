"""主动呼唤端点(方案文档 §1.5)。

GET  /proactive/invitations  客户端 30s 轮询:发现新的 pending 呼唤 → 通知 + 切换会话
POST /proactive/trigger      手动立即触发一次(绕过时间窗与每日上限)——联调/验收用
"""

import uuid
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user_id, get_db
from app.config import get_settings
from app.jobs.tasks.proactive import generate_proactive_invitation
from app.models import Persona, ProactiveInvitation
from app.schemas import ProactiveInvitationOut

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/proactive", tags=["proactive"])

_LIST_LIMIT = 50

# 手动触发的场景基调(不属于任何时间窗)
_MANUAL_SCENE = "一个平常的时刻,你忽然想到用户,想主动跟他说说话"


@router.get("/invitations", response_model=list[ProactiveInvitationOut])
async def list_invitations(
    invitation_status: str | None = Query(default=None, alias="status"),
    user_id: uuid.UUID = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
) -> list[ProactiveInvitationOut]:
    """呼唤记录列表;?status=pending 是客户端轮询的主用法。"""
    query = select(ProactiveInvitation).where(ProactiveInvitation.user_id == user_id)
    if invitation_status is not None:
        query = query.where(ProactiveInvitation.status == invitation_status)
    rows = await db.scalars(query.order_by(ProactiveInvitation.sent_at.desc()).limit(_LIST_LIMIT))
    return [ProactiveInvitationOut.model_validate(r) for r in rows]


@router.post("/trigger", response_model=ProactiveInvitationOut, status_code=status.HTTP_201_CREATED)
async def trigger_invitation(
    user_id: uuid.UUID = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
) -> ProactiveInvitationOut:
    """手动触发:window=manual,window_key 带随机后缀(不占用时间窗幂等键)。"""
    settings = get_settings()
    persona = await db.scalar(
        select(Persona).order_by(Persona.is_default.desc(), Persona.created_at.asc()).limit(1)
    )
    if persona is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "尚无人设,请先启动后端跑种子")
    try:
        now_local = datetime.now(UTC).astimezone(ZoneInfo(settings.proactive_timezone))
    except Exception:
        now_local = datetime.now(UTC)
    try:
        invitation = await generate_proactive_invitation(
            db,
            user_id=user_id,
            persona=persona,
            window_name="manual",
            window_key=f"manual:{uuid.uuid4().hex[:12]}",
            scene=_MANUAL_SCENE,
            now_local=now_local,
            settings=settings,
        )
    except RuntimeError as exc:  # 未配置 LLM Key
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from None
    except Exception as exc:
        logger.exception("proactive_trigger_failed", user=str(user_id))
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"主动呼唤生成失败:{exc}") from None
    if invitation is None:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "模型返回了空内容,请重试")
    return ProactiveInvitationOut.model_validate(invitation)
