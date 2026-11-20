"""启动种子：默认人设（upsert）+ 系统提示词模板 v1（只插不改，技术栈文档 §4.4）。

人设以 templates.py 的 DEFAULT_PERSONAS 为唯一事实源：库里没有就插入，
有差异就更新——改完文件重启后端即生效，无需手动同步数据库。
（提示词模板版本仍走「新建版本→生效」，不原地修改。）

在 lifespan 中执行；库表未就绪（迁移未跑）只告警不崩溃，
保证「先起服务后跑迁移」的本地开发顺序也能工作。
"""

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.prompts.templates import (
    CHAT_SYSTEM_TEMPLATE_NAME,
    CHAT_SYSTEM_TEMPLATE_V1,
    CHAT_SYSTEM_TEMPLATE_VARIABLES,
    DEFAULT_PERSONAS,
)
from app.db.session import SessionLocal
from app.models import Persona, PromptTemplate, PromptVersion

logger = structlog.get_logger(__name__)


async def seed_defaults() -> None:
    try:
        async with SessionLocal() as db:
            await _seed_personas(db)
            await _seed_chat_system_template(db)
            await db.commit()
    except Exception:
        # 表不存在（alembic upgrade 未跑）等：种子失败不影响 API 启动
        logger.exception("seed_defaults_failed")


async def _seed_personas(db: AsyncSession) -> None:
    for persona in DEFAULT_PERSONAS:
        name = str(persona["name"])
        row = await db.scalar(select(Persona).where(Persona.name == name))
        if row is None:
            db.add(Persona(**persona))  # type: ignore[arg-type]
            logger.info("seed_persona_created", name=name)
            continue
        changed: list[str] = []
        for field, value in persona.items():
            if getattr(row, field) != value:
                setattr(row, field, value)
                changed.append(field)
        if changed:
            logger.info("seed_persona_updated", name=name, fields=changed)


async def _seed_chat_system_template(db: AsyncSession) -> None:
    template = await db.scalar(
        select(PromptTemplate).where(PromptTemplate.name == CHAT_SYSTEM_TEMPLATE_NAME)
    )
    if template is None:
        template = PromptTemplate(
            name=CHAT_SYSTEM_TEMPLATE_NAME,
            description="AI 伴侣对话系统提示词（人设 + 记忆注入位）",
        )
        db.add(template)
        await db.flush()
        logger.info("seed_prompt_template_created", name=CHAT_SYSTEM_TEMPLATE_NAME)

    has_v1 = await db.scalar(
        select(PromptVersion.id).where(
            PromptVersion.template_id == template.id, PromptVersion.version == 1
        )
    )
    if has_v1 is None:
        db.add(
            PromptVersion(
                template_id=template.id,
                version=1,
                content=CHAT_SYSTEM_TEMPLATE_V1,
                variables=CHAT_SYSTEM_TEMPLATE_VARIABLES,
                is_published=True,
            )
        )
        logger.info(
            "seed_prompt_version_created", template=CHAT_SYSTEM_TEMPLATE_NAME, version=1
        )
