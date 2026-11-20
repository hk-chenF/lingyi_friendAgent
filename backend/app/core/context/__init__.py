"""上下文组装（§4.2，产品壁垒之一：纯函数、可单测、可回放）。"""

from app.core.context.assembler import MessageRef, build_messages

__all__ = ["MessageRef", "build_messages"]
