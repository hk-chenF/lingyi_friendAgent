"""LLM 网关模型列表组装测试（纯函数，不发真实请求）。"""

from app.config import Settings
from app.llm.gateway import build_model_list


def test_no_keys_returns_empty(settings: Settings) -> None:
    assert build_model_list(settings) == []


def test_zhipu_key_only(settings: Settings) -> None:
    s = settings.model_copy(update={"zhipu_api_key": "sk-test"})
    model_list = build_model_list(s)
    assert [m["model_name"] for m in model_list] == ["glm"]
    assert model_list[0]["litellm_params"]["api_key"] == "sk-test"
    assert model_list[0]["litellm_params"]["api_base"].startswith("https://open.bigmodel.cn")


def test_multiple_keys_sorted_by_provider_order(settings: Settings) -> None:
    s = settings.model_copy(
        update={"deepseek_api_key": "sk-ds", "openai_api_key": "sk-oa"}
    )
    assert [m["model_name"] for m in build_model_list(s)] == ["deepseek-chat", "gpt-4o-mini"]


def test_json_override_takes_precedence(settings: Settings) -> None:
    s = settings.model_copy(
        update={
            "litellm_models": (
                '[{"model_name": "x", "litellm_params": '
                '{"model": "openai/x", "api_key": "k"}}]'
            )
        }
    )
    assert build_model_list(s) == [
        {"model_name": "x", "litellm_params": {"model": "openai/x", "api_key": "k"}}
    ]
