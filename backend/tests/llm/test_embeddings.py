"""Embedding 网关供应商解析测试（纯配置逻辑，不发真实请求）。"""

from types import SimpleNamespace
from typing import Any

import pytest

from app.config import Settings
from app.llm.embeddings import EmbeddingGateway


def test_auto_no_keys_disabled(settings: Settings) -> None:
    gateway = EmbeddingGateway(settings)
    assert not gateway.available


def test_auto_prefers_zhipu(settings: Settings) -> None:
    s = settings.model_copy(update={"zhipu_api_key": "sk-zp", "dashscope_api_key": "sk-ds"})
    gateway = EmbeddingGateway(s)
    assert gateway.available


def test_auto_falls_back_to_dashscope(settings: Settings) -> None:
    s = settings.model_copy(update={"dashscope_api_key": "sk-ds"})
    gateway = EmbeddingGateway(s)
    assert gateway.available


def test_explicit_provider_missing_key_raises(settings: Settings) -> None:
    s = settings.model_copy(update={"embedding_provider": "zhipu"})
    with pytest.raises(RuntimeError, match="未配置"):
        EmbeddingGateway(s)


def test_disabled(settings: Settings) -> None:
    s = settings.model_copy(update={"zhipu_api_key": "sk-zp", "embedding_provider": "disabled"})
    gateway = EmbeddingGateway(s)
    assert not gateway.available


async def test_embed_returns_empty_when_unavailable(settings: Settings) -> None:
    gateway = EmbeddingGateway(settings)
    assert gateway.available is False
    assert await gateway.embed(["你好"]) == []


async def test_embed_batches_within_vendor_limit(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """25 条文本 → 按厂商单请求上限分 3 批（10/10/5），结果按输入顺序拼接。

    厂商返回故意乱序（reversed），验证网关按 index 排序还原输入顺序——
    replace_stories 等调用方靠 zip 配对，乱序会导致故事和向量错位。
    """
    s = settings.model_copy(update={"dashscope_api_key": "sk-ds", "embedding_dimensions": 1})
    gateway = EmbeddingGateway(s)
    calls: list[list[str]] = []

    async def fake_aembedding(**kwargs: Any) -> Any:
        batch: list[str] = kwargs["input"]
        calls.append(list(batch))
        data = [
            {"index": i, "embedding": [float(len(text))]} for i, text in enumerate(batch)
        ]
        return SimpleNamespace(data=list(reversed(data)))

    monkeypatch.setattr("app.llm.embeddings.litellm.aembedding", fake_aembedding)
    texts = [f"文本{i}" * (i % 4 + 1) for i in range(25)]
    vectors = await gateway.embed(texts)

    assert [len(call) for call in calls] == [10, 10, 5]
    assert vectors == [[float(len(text))] for text in texts]
