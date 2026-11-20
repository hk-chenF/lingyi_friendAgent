"""LLM 接入层（§4.1）：LiteLLM 网关 + embedding 网关。

注意：下面的环境变量必须在任何 litellm 导入之前执行（包 __init__ 先于
子模块 body），因为 litellm.constants 在自身导入时就读取该变量，决定是否
远程拉取模型价格表——国内网络下该请求会超时重试、拖慢启动数分钟。
"""

import os

os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")

from app.llm.gateway import LLMGateway, build_model_list, get_gateway

__all__ = ["LLMGateway", "build_model_list", "get_gateway"]
