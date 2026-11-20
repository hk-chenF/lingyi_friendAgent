"""Embedding 网关（L3 情景记忆的向量化入口，技术栈文档 §4.3）。

与 LLMGateway 同构：LiteLLM 统一 OpenAI 兼容 /embeddings 调用。
一期只内置输出维度 = 1024 的厂商模型（与 embeddings 表 Vector(1024) 对齐）：
  - zhipu     embedding-3（dimensions=1024）
  - dashscope text-embedding-v3（默认 1024）
未配置任何可用 Key 时 embedding_provider 解析为 disabled，
L3 记忆优雅降级（检索返回空、入库任务跳过），不影响对话主流程。
"""

from typing import Any

import litellm
import structlog

from app.config import Settings, get_settings

logger = structlog.get_logger(__name__)

_PROVIDERS: dict[str, dict[str, Any]] = {
    "zhipu": {
        "model": "openai/embedding-3",
        "api_base": "https://open.bigmodel.cn/api/paas/v4",
        "key_attr": "zhipu_api_key",
        "extra": {"dimensions": 1024},
    },
    "dashscope": {
        "model": "openai/text-embedding-v3",
        "api_base": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "key_attr": "dashscope_api_key",
        "extra": {},
    },
}


# 厂商单次请求的文本条数上限：DashScope text-embedding-v3 为 10，
# 按最严的取值统一分批（智谱 embedding-3 上限更宽，同样兼容）
_EMBED_BATCH_SIZE = 10


class EmbeddingGateway:
    """应用内共享的向量化入口；解析失败 / 未配置时 available=False。"""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._provider = self._resolve_provider()

    def _resolve_provider(self) -> dict[str, Any] | None:
        name = self._settings.embedding_provider
        if name == "disabled":
            return None
        if name != "auto":
            provider = _PROVIDERS[name]
            if not getattr(self._settings, provider["key_attr"]):
                raise RuntimeError(
                    f"APP_EMBEDDING_PROVIDER={name} 但未配置对应的厂商 API Key"
                )
            return provider
        # auto：按已配置的 Key 依次挑（zhipu → dashscope）
        for provider in _PROVIDERS.values():
            if getattr(self._settings, provider["key_attr"]):
                return provider
        logger.info("embedding_disabled_no_provider_key")
        return None

    @property
    def available(self) -> bool:
        return self._provider is not None

    async def embed(self, texts: list[str]) -> list[list[float]]:
        """批量向量化；超过厂商单请求上限自动分批，结果按输入顺序拼接。

        维度与配置不符时抛错（保护 embeddings 表不被写坏）。
        """
        if self._provider is None or not texts:
            return []
        vectors: list[list[float]] = []
        for start in range(0, len(texts), _EMBED_BATCH_SIZE):
            batch = texts[start : start + _EMBED_BATCH_SIZE]
            response = await litellm.aembedding(
                model=self._provider["model"],
                input=batch,
                api_key=getattr(self._settings, self._provider["key_attr"]),
                api_base=self._provider["api_base"],
                **self._provider["extra"],
            )
            # OpenAI 兼容接口每条结果带 index；按 index 排序保证与输入同序
            # （replace_stories 等调用方靠 zip 配对，顺序错了记忆就串了）
            items = sorted(response.data, key=lambda item: item["index"])
            vectors.extend(item["embedding"] for item in items)
        for vector in vectors:
            if len(vector) != self._settings.embedding_dimensions:
                raise ValueError(
                    f"embedding 模型输出维度 {len(vector)} 与表定义 "
                    f"{self._settings.embedding_dimensions} 不一致："
                    "请更换模型或同步修改 embeddings 表与 APP_EMBEDDING_DIMENSIONS"
                )
        return vectors


_embedder: EmbeddingGateway | None = None


def get_embedder() -> EmbeddingGateway:
    """进程内单例；测试可通过重新赋值 app.llm.embeddings._embedder 替换。"""
    global _embedder
    if _embedder is None:
        _embedder = EmbeddingGateway(get_settings())
    return _embedder
