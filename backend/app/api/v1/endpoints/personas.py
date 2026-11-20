"""人设端点（技术栈文档 §4.6）。"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user_id, get_db
from app.models import Persona
from app.schemas import PersonaOut, PersonaUpdate

router = APIRouter(prefix="/personas", tags=["personas"])


@router.get("", response_model=list[PersonaOut])
async def list_personas(
    user_id: uuid.UUID = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
) -> list[PersonaOut]:
    """人设全量列表（数量小，无需分页）；默认人设排最前。"""
    rows = await db.scalars(select(Persona).order_by(Persona.is_default.desc(), Persona.name))
    return [PersonaOut.model_validate(p) for p in rows]


@router.patch("/{persona_id}", response_model=PersonaOut)
async def update_persona(
    persona_id: uuid.UUID,
    body: PersonaUpdate,
    user_id: uuid.UUID = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
) -> PersonaOut:
    """人设调整：服务端生效，多端一致（§4.6）。"""
    persona = await db.get(Persona, persona_id)
    if persona is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "人设不存在")
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(persona, field, value)
    await db.commit()
    return PersonaOut.model_validate(persona)
