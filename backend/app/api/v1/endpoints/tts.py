"""TTS 端点：POST /tts/synthesize 整段合成返回 WAV（audio/wav）。

前端「语音开关」消费方式：AI 回复 SSE 文字流结束（done）后，把完整文本
一次性 POST 过来合成再播放——不按 delta 分句合成，保证语音完整不断续。

管线：配音改编（adapter，书面语→口语台词+情绪指令，失败自动回退）
    → 清洗合成（synthesizer，零一复刻音色 APP_TTS_VOICE_LINGYI）。
实现与坑位见 app/tts/adapter.py、app/tts/synthesizer.py。
"""

import uuid

import structlog
from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.api.deps import get_current_user_id
from app.schemas import TTSSynthesizeRequest
from app.tts import get_synthesizer, rewrite_for_speech

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/tts", tags=["tts"])


@router.post("/synthesize")
async def synthesize_speech(
    body: TTSSynthesizeRequest,
    user_id: uuid.UUID = Depends(get_current_user_id),
) -> Response:
    synthesizer = get_synthesizer()
    if not synthesizer.enabled:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "TTS 未配置：.env 缺 APP_TTS_API_KEY / APP_TTS_VOICE_LINGYI",
        )
    # 配音改编（内部已兜错，不会抛）：书面语/动作叙述 → 口语台词；
    # 不带情绪指令合成——2026-11-20 实测裸音色最自然（adapter.py docstring）
    spoken = await rewrite_for_speech(body.text, user_id=user_id)
    try:
        audio = await synthesizer.synthesize(spoken)
    except RuntimeError as exc:  # 上游 4xx/5xx、空音频
        logger.warning("tts_upstream_failed", user=str(user_id), error=str(exc))
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"语音合成失败：{exc}") from None
    except Exception as exc:
        logger.exception("tts_synthesize_failed", user=str(user_id))
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"语音合成失败：{exc}") from None
    return Response(content=audio, media_type="audio/wav")
