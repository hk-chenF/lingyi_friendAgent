"""TTS 端点：
- POST /tts/synthesize  整段合成返回完整 WAV（audio/wav）——主动呼唤问候等一次性场景
- POST /tts/stream      流式合成，SSE 逐块下发音频——对话「边出字边说话」

对话消费方式（2026-11 流式改造）：前端把 AI 回复的文字流按标点切成句子，
每句 POST /tts/stream，audio 事件里的 base64 块喂 Web Audio 无缝排队播放；
文字与语音并行，语音滞后文字约一句，不再等整段回复出完。

/tts/stream 事件协议（与对话 SSE 同风格）：
    event=audio  data={"data": "<base64 音频块>"}   48kHz 16bit 单声道；每次合成的
                                                    首块自带 WAV RIFF 头，播放端剥壳取 PCM
    event=done   data={}                            本句合成完毕
    event=error  data={"detail": "…"}                出错即终止（前端跳过该句，不中断文字流）

管线：配音改编（adapter，书面语→口语台词，失败自动回退）
    → 清洗 → 流式合成转发（synthesizer，音色 APP_TTS_VOICE_LINGYI）。
实现与坑位见 app/tts/adapter.py、app/tts/synthesizer.py。
"""

import base64
import json
import uuid
from collections.abc import AsyncIterator

import structlog
from fastapi import APIRouter, Depends, HTTPException, Response, status
from sse_starlette.sse import EventSourceResponse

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


def _sse(event: str, payload: dict) -> dict:
    """与 conversations.py 同款 SSE 事件封装。"""
    return {"event": event, "data": json.dumps(payload, ensure_ascii=False)}


@router.post("/stream")
async def stream_speech(
    body: TTSSynthesizeRequest,
    user_id: uuid.UUID = Depends(get_current_user_id),
) -> EventSourceResponse:
    synthesizer = get_synthesizer()
    if not synthesizer.enabled:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "TTS 未配置：.env 缺 APP_TTS_API_KEY / APP_TTS_VOICE_LINGYI",
        )

    async def gen() -> AsyncIterator[dict]:
        try:
            # 逐句改编（内部已兜错，不会抛）：短句改编快，语音能紧跟文字流
            spoken = await rewrite_for_speech(body.text, user_id=user_id)
            async for block in synthesizer.synthesize_stream(spoken):
                yield _sse("audio", {"data": base64.b64encode(block).decode("ascii")})
            yield _sse("done", {})
        except Exception as exc:  # 上游失败只终止本句语音，文字对话不受影响
            logger.warning("tts_stream_failed", user=str(user_id), error=str(exc))
            yield _sse("error", {"detail": f"语音合成失败：{exc}"})

    return EventSourceResponse(gen())
