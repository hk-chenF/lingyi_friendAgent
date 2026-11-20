"""结构化日志（structlog）：dev 彩色控制台，staging/prod JSON 每行一条。"""

import logging
import sys
from typing import Any

import structlog


def setup_logging(env: str = "dev") -> None:
    renderer: Any = (
        structlog.dev.ConsoleRenderer() if env == "dev" else structlog.processors.JSONRenderer()
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.INFO),
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )
    logging.basicConfig(format="%(message)s", stream=sys.stdout, level=logging.INFO)
    # 第三方库降噪
    for noisy in ("uvicorn.access", "httpx", "litellm"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
