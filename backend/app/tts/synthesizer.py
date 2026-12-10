"""TTS 合成网关（qwen-audio-3.1-tts-flash · 北京专属 MaaS 端点）。

两个已验证的坑（2026-11 联调结论，改动前先看）：
- 合成路径是 ``/api/v1/services/audio/tts/SpeechSynthesizer``；
  ``multimodal-generation/generation`` 是 ASR 的路径，误用报 InvalidParameter。
- 必须 SSE 流式（``X-DashScope-SSE: enable``）：非流式长文本 ~4 秒即截断；
  把 SSE 事件里 ``output.audio.data`` 的 base64 块顺序拼接即完整 WAV
  （采样率取 tts_sample_rate，当前 48kHz，16bit 单声道，首块自带 RIFF 头）。

与 llm/gateway 同款单例形态：get_synthesizer() 全局复用。
"""

import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import AsyncIterator

import httpx
import structlog

from app.config import Settings, get_settings

logger = structlog.get_logger(__name__)

_SYNTHESIS_PATH = "/api/v1/services/audio/tts/SpeechSynthesizer"

# ── 合成前文本清洗（只影响发音，不改动落库原文）──
# LLM 回复常带 Markdown 记号 / emoji / 动作星号，直接送 TTS 会读得僵硬卡顿
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")  # [文字](url) → 文字
_MD_INLINE = re.compile(r"\*\*\*|___|\*\*|__|\*|_|~~|`+")  # 强调/代码/动作星号
_EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF"
    "\u2B00-\u2BFF\uFE0F\u200D]+"
)
_HEADING = re.compile(r"^#{1,6}\s*", re.M)
_LIST_MARKER = re.compile(r"^\s*[-*+]\s+", re.M)
_REPEAT_PUNCT = re.compile(r"([。！？；，、!?;,.])\1+")


def prepare_text_for_tts(text: str) -> str:
    """把 LLM 回复清洗成适合朗读的纯文本：断句靠标点而非符号噪音。"""
    text = _LINK.sub(r"\1", text)
    text = _HEADING.sub("", text)
    text = _LIST_MARKER.sub("", text)
    text = _MD_INLINE.sub("", text)
    text = _EMOJI.sub("", text)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\s*\n+\s*", "。", text)  # 换行 → 句号，给出明确停顿
    text = re.sub(r"([：:，,、；;。！？!?…])。", r"\1", text)  # 标点后不叠句号
    text = _REPEAT_PUNCT.sub(r"\1", text)  # ？？→？ 。。→。 避免拖沓重复停顿
    text = text.strip("。 ")
    if text and text[-1] not in "。！？!?…":
        text += "。"  # 保证以终止标点收尾，模型才知道话讲完了
    return text


def _find_ffmpeg() -> str | None:
    """定位 ffmpeg：优先 PATH，其次 winget 包目录（Links 别名要新 shell 才生效）。"""
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    pkg_root = os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Packages")
    if os.path.isdir(pkg_root):
        for d in os.listdir(pkg_root):
            if not d.lower().startswith("gyan.ffmpeg"):
                continue
            for sub in os.listdir(os.path.join(pkg_root, d)):
                cand = os.path.join(pkg_root, d, sub, "bin", "ffmpeg.exe")
                if os.path.exists(cand):
                    return cand
    return None


def apply_speed(wav: bytes, tempo: float) -> bytes:
    """ffmpeg atempo 变速不变调；找不到 ffmpeg 时原样返回（功能降级不致命）。"""
    exe = _find_ffmpeg()
    if exe is None:
        logger.warning("tts_ffmpeg_not_found_skip_speed", tempo=tempo)
        return wav
    with tempfile.TemporaryDirectory() as td:
        src = os.path.join(td, "in.wav")
        dst = os.path.join(td, "out.wav")
        with open(src, "wb") as f:
            f.write(wav)
        try:
            subprocess.run(
                [exe, "-y", "-i", src, "-filter:a", f"atempo={tempo}", dst],
                check=True,
                capture_output=True,
            )
        except subprocess.CalledProcessError as exc:
            logger.warning("tts_atempo_failed", error=exc.stderr[-200:].decode("utf-8", "ignore"))
            return wav
        with open(dst, "rb") as f:
            return f.read()


class TTSSynthesizer:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    @property
    def enabled(self) -> bool:
        """Key 与复刻音色 ID 都配置了才算可用（端点据此决定 503）。"""
        s = self._settings
        return bool(s.tts_api_key and s.tts_voice_lingyi)

    def _prepare(self, text: str) -> str:
        """配置校验 + 合成前清洗；不可合成时抛 RuntimeError。"""
        s = self._settings
        if not s.tts_api_key or not s.tts_voice_lingyi:
            raise RuntimeError("TTS 未配置：.env 缺 APP_TTS_API_KEY / APP_TTS_VOICE_LINGYI")
        cleaned = prepare_text_for_tts(text)
        if not cleaned:
            raise RuntimeError("文本清洗后无可朗读内容（全是符号/表情）")
        return cleaned

    def _request_parts(
        self, cleaned: str, instruction: str | None
    ) -> tuple[str, dict[str, object], dict[str, str]]:
        s = self._settings
        input_body: dict[str, object] = {
            "text": cleaned,
            "voice": s.tts_voice_lingyi,
            "format": "wav",
            "sample_rate": s.tts_sample_rate,
        }
        # 默认不下发 instruction（裸表现最自然）；方言等特殊场景经 APP_TTS_INSTRUCTION 开启
        effective = instruction or s.tts_instruction
        if effective:
            input_body["instruction"] = effective
        payload = {"model": s.tts_model, "input": input_body}
        headers = {
            "Authorization": f"Bearer {s.tts_api_key}",
            "Content-Type": "application/json",
            "X-DashScope-SSE": "enable",  # 非流式会截断长文本，勿关
        }
        url = f"{s.tts_endpoint.rstrip('/')}{_SYNTHESIS_PATH}"
        return url, payload, headers

    async def synthesize_stream(
        self, text: str, instruction: str | None = None
    ) -> AsyncIterator[bytes]:
        """流式合成：上游音频块（48kHz 16bit 单声道，首块自带 RIFF 头）到达即产出。

        APP_TTS_SPEED≠1.0 时无法逐块变速（ffmpeg atempo 需要完整音频），
        退化为整段聚合 → 变速 → 一次性产出。
        上游异常统一抛 RuntimeError，由端点映射为 502/503 或 SSE error 事件。
        """
        s = self._settings
        raw_chars = len(text)
        cleaned = self._prepare(text)
        url, payload, headers = self._request_parts(cleaned, instruction)
        need_speed = abs(s.tts_speed - 1.0) > 0.01

        audio = bytearray()  # 仅 need_speed 时聚合用
        chunks = 0
        # 长回复整段合成可能要几十秒，超时放宽到 3 分钟
        async with (
            httpx.AsyncClient(timeout=httpx.Timeout(180.0)) as client,
            client.stream("POST", url, json=payload, headers=headers) as resp,
        ):
            if resp.status_code != 200:
                body = await resp.aread()
                detail = body[:300].decode("utf-8", "ignore")
                raise RuntimeError(f"TTS 上游 HTTP {resp.status_code}：{detail}")
            async for line in resp.aiter_lines():
                if not line.startswith("data:"):
                    continue
                chunk = line[5:].strip()
                if not chunk or chunk == "[DONE]":
                    continue
                try:
                    obj = json.loads(chunk)
                except json.JSONDecodeError:
                    continue
                audio_obj = (obj.get("output") or {}).get("audio") or {}
                if audio_obj.get("data"):
                    block = base64.b64decode(audio_obj["data"])
                    chunks += 1
                    if need_speed:
                        audio += block
                    else:
                        yield block

        if chunks == 0:
            raise RuntimeError("TTS 上游未返回音频块")
        if need_speed:
            yield apply_speed(bytes(audio), s.tts_speed)
        logger.info(
            "tts_streamed",
            chars=raw_chars,
            cleaned_chars=len(cleaned),
            chunks=chunks,
            speed=s.tts_speed,
        )

    async def synthesize(self, text: str, instruction: str | None = None) -> bytes:
        """整段合成，返回完整 WAV 字节（内部聚合 synthesize_stream）。"""
        audio = bytearray()
        async for block in self.synthesize_stream(text, instruction):
            audio += block
        return bytes(audio)


_synthesizer: TTSSynthesizer | None = None


def get_synthesizer() -> TTSSynthesizer:
    global _synthesizer  # 与 llm/gateway.get_gateway 同款进程级单例
    if _synthesizer is None:
        _synthesizer = TTSSynthesizer(get_settings())
    return _synthesizer
