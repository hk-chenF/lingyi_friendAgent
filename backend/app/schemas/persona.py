"""人设（§4.6）。"""

import uuid

from pydantic import BaseModel, ConfigDict


class PersonaOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    setting: str
    voice: str | None
    avatar_url: str | None
    is_default: bool


class PersonaUpdate(BaseModel):
    """PATCH /personas/{id}：人设调整服务端生效，多端一致（§4.6）。"""

    name: str | None = None
    setting: str | None = None
    voice: str | None = None
