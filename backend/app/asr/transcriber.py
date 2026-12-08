"""ASR 语音识别网关：百炼 OpenAI 兼容 audio/transcriptions（multipart 直传）。

为什么走 compatible-mode 而非原生 ASR：原生识别/转写接口只收公网 file_urls
或专属 WebSocket（wss），后端拿到用户上传的录音 blob 无法直传；
OpenAI 兼容的 POST /compatible-mode/v1/audio/transcriptions 直接收
multipart 音频文件，返回 {"text": "..."}，复用普通 DASHSCOPE_API_KEY。

模型 qwen3-asr-flash：整段识别（单次最长约 4 分钟音频），中英文友好。
客户端已把录音统一转成 16kHz 16bit 单声道 WAV（两端口径见各端 lib/asr.ts），
格式可控；上游异常统一抛 RuntimeError，由端点映射为 502/503。

与 TTS 同款单例形态：get_transcriber() 全局复用（见 transcriber.py 底部）。
"""

import httpx
import structlog

from app.config import Settings, get_settings

logger = structlog.get_logger(__name__)

_TRANSCRIBE_PATH = "/audio/transcriptions"


class ASRTranscriber:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    @property
    def enabled(self) -> bool:
        """有 DASHSCOPE key（或 APP_ASR_API_KEY 覆盖）才可用，端点据此决定 503。"""
        return bool(self._api_key())

    def _api_key(self) -> str | None:
        s = self._settings
        return s.asr_api_key or s.dashscope_api_key

    async def transcribe(
        self,
        audio: bytes,
        *,
        filename: str = "speech.wav",
        content_type: str = "audio/wav",
    ) -> str:
        """整段识别，返回纯文本；上游 4xx/5xx / 空文本抛 RuntimeError。"""
        s = self._settings
        key = self._api_key()
        if not key:
            raise RuntimeError("ASR 未配置：.env 缺 DASHSCOPE_API_KEY")
        url = f"{s.asr_endpoint.rstrip('/')}{_TRANSCRIBE_PATH}"
        files = {"file": (filename, audio, content_type)}
        data = {"model": s.asr_model}
        headers = {"Authorization": f"Bearer {key}"}
        async with httpx.AsyncClient(timeout=httpx.Timeout(60.0)) as client:
            resp = await client.post(url, data=data, files=files, headers=headers)
        if resp.status_code != 200:
            detail = resp.text[:300]
            raise RuntimeError(f"ASR 上游 HTTP {resp.status_code}：{detail}")
        try:
            payload = resp.json()
        except ValueError as exc:
            raise RuntimeError(f"ASR 上游返回非 JSON：{resp.text[:200]}") from exc
        # OpenAI 兼容返回 {"text": ...}；兼容原生 {output.text} 形态便于切换
        text = str((payload.get("text") or "") or (payload.get("output") or {}).get("text") or "").strip()
        if not text:
            raise RuntimeError("ASR 上游未返回识别文本")
        logger.info("asr_transcribed", filename=filename, chars=len(text))
        return text


_transcriber: ASRTranscriber | None = None


def get_transcriber() -> ASRTranscriber:
    global _transcriber  # 与 tts/get_synthesizer、llm/gateway 同款进程级单例
    if _transcriber is None:
        _transcriber = ASRTranscriber(get_settings())
    return _transcriber