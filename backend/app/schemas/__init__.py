"""Pydantic 请求 / 响应模型（对外 API 契约）。"""

from app.schemas.auth import TokenResponse, UserOut, UserRegister
from app.schemas.conversation import (
    ConversationArchiveOut,
    ConversationCreate,
    ConversationOut,
    MessageCreate,
    MessageOut,
    MessagePage,
)
from app.schemas.persona import PersonaOut, PersonaUpdate
from app.schemas.proactive import ProactiveInvitationOut
from app.schemas.tts import TTSSynthesizeRequest

__all__ = [
    "ConversationArchiveOut",
    "ConversationCreate",
    "ConversationOut",
    "MessageCreate",
    "MessageOut",
    "MessagePage",
    "PersonaOut",
    "PersonaUpdate",
    "ProactiveInvitationOut",
    "TTSSynthesizeRequest",
    "TokenResponse",
    "UserOut",
    "UserRegister",
]
