"""LLM 网关（LiteLLM Router 封装，技术栈文档 §4.1）。

一期以库形态内嵌：所有厂商统一为 OpenAI 兼容格式（chat.completions），
业务代码只认 model_name 别名（glm / deepseek-chat / qwen-plus / gpt-4o-mini），
不感知具体厂商。每次调用落 llm_call_logs（一期监控数据源）。

二期切换为独立 LiteLLM Proxy 时，仅替换本模块实现，上层不动（§7）。
"""

import json
import time
from collections.abc import AsyncIterator
from typing import Any

import structlog
from litellm import Router
from sqlalchemy import insert

from app.config import Settings, get_settings
from app.db.session import SessionLocal
from app.models import LLMCallLog

# LITELLM_LOCAL_MODEL_COST_MAP=True（跳过价格表远程拉取）在 app/llm/__init__.py
# 里设置，必须先于 litellm 导入执行才生效。

logger = structlog.get_logger(__name__)

# 各厂商 OpenAI 兼容接入参数；model 名以各平台最新文档为准，
# 可经 APP_LITELLM_MODELS（JSON）整体覆盖，见 .env.example
_PROVIDERS: dict[str, dict[str, Any]] = {
    "glm": {
        "model": "openai/glm-4.6",
        "api_base": "https://open.bigmodel.cn/api/paas/v4",
    },
    "deepseek-chat": {
        "model": "openai/deepseek-chat",
        "api_base": "https://api.deepseek.com/v1",
    },
    "qwen-plus": {
        "model": "openai/qwen-plus",
        "api_base": "https://dashscope.aliyuncs.com/compatible-mode/v1",
    },
    "gpt-4o-mini": {
        "model": "openai/gpt-4o-mini",
    },
}


def build_model_list(settings: Settings) -> list[dict[str, Any]]:
    """按已配置的厂商 Key 组装 litellm Router 的 model_list（纯函数，可单测）。"""
    if settings.litellm_models:
        return json.loads(settings.litellm_models)  # 显式配置则完全覆盖
    api_keys: dict[str, str | None] = {
        "glm": settings.zhipu_api_key,
        "deepseek-chat": settings.deepseek_api_key,
        "qwen-plus": settings.dashscope_api_key,
        "gpt-4o-mini": settings.openai_api_key,
    }
    return [
        {
            "model_name": model_name,
            "litellm_params": {**params, "api_key": api_keys[model_name]},
        }
        for model_name, params in _PROVIDERS.items()
        if api_keys[model_name]
    ]


class LLMGateway:
    """应用内共享的 LLM 调用入口；未配置任何 Key 时惰性报错而非启动崩溃。"""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._router: Router | None = None
        self._model_names: set[str] = set()

    def _ensure_router(self) -> Router:
        if self._router is None:
            model_list = build_model_list(self._settings)
            if not model_list:
                raise RuntimeError(
                    "未配置任何 LLM 厂商 API Key：请在根目录 .env 填写 "
                    "ZHIPU_API_KEY / DEEPSEEK_API_KEY / DASHSCOPE_API_KEY / OPENAI_API_KEY"
                )
            self._router = Router(
                model_list=model_list,
                timeout=self._settings.llm_timeout_seconds,
                num_retries=self._settings.llm_num_retries,
            )
            self._model_names = {m["model_name"] for m in model_list}
        return self._router

    def resolve_model(self, requested: str | None = None) -> str:
        """把请求里的模型名解析为已配置的别名。"""
        self._ensure_router()
        model = requested or self._settings.default_model
        if model in self._model_names:
            return model
        if len(self._model_names) == 1:  # 只配了一家时自动回退，方便本地起步
            fallback = next(iter(self._model_names))
            logger.warning("model_fallback", requested=model, using=fallback)
            return fallback
        raise ValueError(f"模型 {model!r} 未配置，可用：{sorted(self._model_names)}")

    async def acompletion(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        user_id: Any = None,
        conversation_id: Any = None,
    ) -> str:
        """非流式补全（后台任务里的摘要 / 抽取用）。"""
        router = self._ensure_router()
        model_name = self.resolve_model(model)
        start = time.perf_counter()
        try:
            # litellm 的消息 TypedDict 与 dict[str, str] 不兼容，属类型层差异
            response = await router.acompletion(
                model=model_name, messages=messages  # type: ignore[arg-type]
            )
        except Exception as exc:
            await self._log_call(
                model_name, user_id, conversation_id, start, status="error", error=str(exc)
            )
            raise
        usage = getattr(response, "usage", None)
        await self._log_call(
            model_name,
            user_id,
            conversation_id,
            start,
            status="ok",
            prompt_tokens=getattr(usage, "prompt_tokens", None),
            completion_tokens=getattr(usage, "completion_tokens", None),
            total_tokens=getattr(usage, "total_tokens", None),
        )
        return response.choices[0].message.content or ""

    async def astream(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        user_id: Any = None,
        conversation_id: Any = None,
    ) -> AsyncIterator[str]:
        """流式返回文本增量（SSE 端点消费）。

        注：消费方中途断开（GeneratorExit）时结束段的调用日志会缺失，
        一期对话闭环实现时再按完整 SSE 生命周期补齐。
        """
        router = self._ensure_router()
        model_name = self.resolve_model(model)
        start = time.perf_counter()
        try:
            stream = await router.acompletion(  # type: ignore[call-overload]
                model=model_name,
                messages=messages,
                stream=True,
            )
            async for chunk in stream:
                delta = None
                if getattr(chunk, "choices", None):
                    delta = chunk.choices[0].delta.content
                if delta:
                    yield delta
        except Exception as exc:
            await self._log_call(
                model_name, user_id, conversation_id, start, status="error", error=str(exc)
            )
            raise
        await self._log_call(model_name, user_id, conversation_id, start, status="ok")

    async def _log_call(
        self,
        model_name: str,
        user_id: Any,
        conversation_id: Any,
        start: float,
        *,
        status: str,
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
        total_tokens: int | None = None,
        error: str | None = None,
    ) -> None:
        """落 llm_call_logs；写日志失败只告警，绝不影响主流程。"""
        latency_ms = int((time.perf_counter() - start) * 1000)
        try:
            async with SessionLocal() as session:
                await session.execute(
                    insert(LLMCallLog).values(
                        user_id=user_id,
                        conversation_id=conversation_id,
                        model_name=model_name,
                        prompt_tokens=prompt_tokens,
                        completion_tokens=completion_tokens,
                        total_tokens=total_tokens,
                        latency_ms=latency_ms,
                        status=status,
                        error_message=error[:2000] if error else None,
                    )
                )
                await session.commit()
        except Exception:
            logger.exception("llm_call_log_write_failed", model=model_name)


_gateway: LLMGateway | None = None


def get_gateway() -> LLMGateway:
    """进程内单例；测试中可通过重新赋值 app.llm.gateway._gateway 替换。"""
    global _gateway
    if _gateway is None:
        _gateway = LLMGateway(get_settings())
    return _gateway
