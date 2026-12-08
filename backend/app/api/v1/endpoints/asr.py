"""ASR 端点：
- POST /asr/transcribe  语音识别：multipart 上传音频，返回 {"text": "..."}

输入契约：客户端已统一把录音转成 16kHz 16bit 单声道 WAV（两端 lib/asr.ts），
单次最长约 4 分钟；上传大小上限 10MB（≈ 8 分钟音频，覆盖识别模型时长上限）。

上游：百炼 compatible-mode（qwen3-asr-flash），复用 DASHSCOPE key；
复用 TTS 的降级哲学——未配置/上游失败只返回错误，不影响文字对话。
"""

import uuid

import structlog
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status

from app.api.deps import get_current_user_id
from app.asr import get_transcriber

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/asr", tags=["asr"])

# 10MB：16kHz 16bit 单声道 WAV ≈ 8 分钟，已超出识别模型 4 分钟时长上限，留足余量
MAX_AUDIO_BYTES = 10 * 1024 * 1024


@router.post("/transcribe")
async def transcribe_audio(
    file: UploadFile = File(...),
    user_id: uuid.UUID = Depends(get_current_user_id),
) -> dict:
    transcriber = get_transcriber()
    if not transcriber.enabled:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "语音识别未配置：.env 缺 DASHSCOPE_API_KEY",
        )
    audio = await file.read()
    if not audio:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "音频文件为空")
    if len(audio) > MAX_AUDIO_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "音频过大（上限 10MB）")
    try:
        text = await transcriber.transcribe(
            audio,
            filename=file.filename or "speech.wav",
            content_type=file.content_type or "audio/wav",
        )
    except RuntimeError as exc:  # 上游 4xx/5xx、空文本
        logger.warning("asr_failed", user=str(user_id), error=str(exc))
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"语音识别失败：{exc}") from None
    return {"text": text}