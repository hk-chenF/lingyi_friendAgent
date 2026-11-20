"""人设与提示词模板版本（技术栈文档 §4.4 / §4.5）。"""

import uuid

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPkMixin


class Persona(UUIDPkMixin, TimestampMixin, Base):
    """AI 伴侣人设：与系统提示词模板分离，一个模板可服务多个人设（§4.4）。"""

    __tablename__ = "personas"

    name: Mapped[str] = mapped_column(String(64), unique=True)
    setting: Mapped[str] = mapped_column(Text)  # 基础设定：性格 / 背景 / 行为准则
    voice: Mapped[str | None] = mapped_column(String(255))  # 语气与说话风格
    avatar_url: Mapped[str | None] = mapped_column(String(512))
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)


class PromptTemplate(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "prompt_templates"

    name: Mapped[str] = mapped_column(String(64), unique=True)  # 如 chat_system
    description: Mapped[str | None] = mapped_column(String(255))


class PromptVersion(UUIDPkMixin, TimestampMixin, Base):
    """提示词版本：发布走「新建版本 → 生效」，不原地修改（§4.4）。"""

    __tablename__ = "prompt_versions"
    __table_args__ = (UniqueConstraint("template_id", "version"),)

    template_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("prompt_templates.id", ondelete="CASCADE"), index=True
    )
    version: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)  # Jinja2 模板
    variables: Mapped[list[str]] = mapped_column(JSONB, default=list)  # 声明的渲染变量
    is_published: Mapped[bool] = mapped_column(Boolean, default=False)
