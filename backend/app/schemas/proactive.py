"""主动呼唤(方案文档 §1.5):客户端轮询的响应契约。"""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ProactiveInvitationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    conversation_id: uuid.UUID | None  # 过期后被删会话 → None,记录仍在
    persona_id: uuid.UUID
    window: str
    content: str
    status: str  # pending | responded | expired
    sent_at: datetime
    responded_at: datetime | None
    expires_at: datetime
