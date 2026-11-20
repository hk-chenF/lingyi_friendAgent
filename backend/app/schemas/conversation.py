"""会话与消息（§4.6，含增量同步游标）。"""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ConversationCreate(BaseModel):
    persona_id: uuid.UUID


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    persona_id: uuid.UUID
    title: str | None
    last_message_at: datetime | None
    created_at: datetime
    updated_at: datetime


class MessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=8000)
    # 可选：指定 Router 模型别名（glm / deepseek-chat / qwen-plus / gpt-4o-mini），
    # 缺省用 APP_DEFAULT_MODEL；未配置的别名会在开流前报 400
    model: str | None = Field(default=None, max_length=64)


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    role: str
    content: str
    token_count: int | None
    created_at: datetime
    updated_at: datetime  # 多端增量同步游标


class MessagePage(BaseModel):
    """增量拉取结果：GET .../messages?since=游标（§4.6）。"""

    items: list[MessageOut]
    has_more: bool


class ConversationArchiveOut(BaseModel):
    """提炼归档结果（POST /conversations/{id}/archive）。

    summary 为 None 表示空会话（无可提炼内容，直接删除）。
    """

    conversation_id: uuid.UUID
    summary: str | None
