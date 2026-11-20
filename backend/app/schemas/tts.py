"""TTS 请求契约（POST /tts/synthesize）。"""

from pydantic import BaseModel, Field


class TTSSynthesizeRequest(BaseModel):
    # 2000 字上限 ≈ 4~5 分钟音频：整段合成的成本与时延安全线，
    # 也覆盖绝大多数 AI 回复长度（前端超长时截断后再送）
    text: str = Field(min_length=1, max_length=2000)
