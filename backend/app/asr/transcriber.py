"""ASR 语音识别网关：百炼 Paraformer 实时识别（WebSocket，wss://dashscope.aliyuncs.com/api-ws/v1/inference）。

协议（阿里云官方 WS API）：run-task → task-started → 二进制音频 → finish-task →
result-generated(sentence_end=true 取最终文本) → task-finished；错误为 task-failed。
复用 DASHSCOPE_API_KEY；APP_ASR_ENDPOINT 可覆盖为业务空间专属域名，
APP_ASR_MODEL 默认 paraformer-realtime-v2（支持任意采样率）。
音频统一归一化为 PCM WAV：前端已转 16k 单声道 WAV；非 WAV 输入走 ffmpeg 兜底转换
（镜像内已装 ffmpeg，原本用于 TTS 变速）。
"""

import asyncio
import json
import subprocess
import tempfile
import uuid
from pathlib import Path

import structlog
import websockets

from app.config import Settings, get_settings

logger = structlog.get_logger(__name__)

_RECV_TIMEOUT = 30.0  # 单事件等待上限；整段识别（<4min 音频）内不会超
_CHUNK = 32000  # 音频分片大小（bytes）


class ASRTranscriber:
    def __init__(self, settings: Settings):
        self._s = settings

    @property
    def enabled(self) -> bool:
        return bool(self._api_key())

    def _api_key(self) -> str | None:
        return self._s.asr_api_key or self._s.dashscope_api_key

    async def transcribe(self, audio: bytes, filename: str = "speech.wav") -> str:
        key = self._api_key()
        if not key:
            raise RuntimeError("ASR 未配置：.env 缺 DASHSCOPE_API_KEY")
        wav = _ensure_pcm_wav(audio, filename)
        sample_rate = _wav_sample_rate(wav)
        return await self._run_ws(wav, sample_rate, key)

    async def _run_ws(self, wav: bytes, sample_rate: int, key: str) -> str:
        task_id = str(uuid.uuid4())
        headers = {"Authorization": f"Bearer {key}", "user-agent": "ai-companion"}
        run_task = {
            "header": {"action": "run-task", "task_id": task_id, "streaming": "duplex"},
            "payload": {
                "task_group": "audio",
                "task": "asr",
                "function": "recognition",
                "model": self._s.asr_model,
                "parameters": {"format": "wav", "sample_rate": sample_rate},
                "input": {},
            },
        }
        finish_task = {
            "header": {"action": "finish-task", "task_id": task_id, "streaming": "duplex"},
            "payload": {"input": {}},
        }
        sentences: list[str] = []
        try:
            async with websockets.connect(
                self._s.asr_endpoint, additional_headers=headers, max_size=2**22
            ) as ws:
                await ws.send(json.dumps(run_task))
                await _wait_started(ws, task_id)
                for i in range(0, len(wav), _CHUNK):
                    await ws.send(wav[i : i + _CHUNK])
                await ws.send(json.dumps(finish_task))
                while True:
                    event = await _next_event(ws, task_id)
                    name = event["header"]["event"]
                    if name == "result-generated":
                        sentence = (event.get("payload") or {}).get("output", {}).get("sentence") or {}
                        if sentence.get("sentence_end") and not sentence.get("heartbeat"):
                            sentences.append(str(sentence.get("text") or ""))
                    elif name == "task-finished":
                        break
                    elif name == "task-failed":
                        raise RuntimeError(
                            f"ASR 上游任务失败：{event['header'].get('error_message') or event['header'].get('error_code')}"
                        )
        except websockets.exceptions.InvalidStatus as exc:
            raise RuntimeError(f"ASR 上游握手失败：HTTP {exc.response.status_code}") from None
        except TimeoutError:
            raise RuntimeError("ASR 上游响应超时") from None
        text = "".join(sentences).strip()
        if not text:
            raise RuntimeError("ASR 上游未返回识别文本")
        return text


async def _wait_started(ws, task_id: str) -> None:
    while True:
        event = await _next_event(ws, task_id)
        name = event["header"]["event"]
        if name == "task-started":
            return
        if name == "task-failed":
            raise RuntimeError(
                f"ASR 上游任务失败：{event['header'].get('error_message') or event['header'].get('error_code')}"
            )


async def _next_event(ws, task_id: str) -> dict:
    raw = await asyncio.wait_for(ws.recv(), timeout=_RECV_TIMEOUT)
    if isinstance(raw, bytes):
        raise RuntimeError("ASR 上游返回意外二进制帧")
    event = json.loads(raw)
    if event.get("header", {}).get("task_id") != task_id:
        return await _next_event(ws, task_id)
    return event


def _ensure_pcm_wav(audio: bytes, filename: str) -> bytes:
    if _is_pcm_wav(audio):
        return audio
    with tempfile.TemporaryDirectory(prefix="asr-") as tmp:
        src = Path(tmp) / Path(filename or "input").name
        dst = Path(tmp) / "out.wav"
        src.write_bytes(audio)
        try:
            subprocess.run(
                ["ffmpeg", "-y", "-i", str(src), "-ac", "1", "-f", "wav", str(dst)],
                check=True,
                timeout=30,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except (subprocess.SubprocessError, OSError) as exc:
            raise RuntimeError("音频需为 WAV（PCM）格式，转码失败") from exc
        return dst.read_bytes()


def _is_pcm_wav(data: bytes) -> bool:
    if len(data) < 44 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return False
    offset = 12
    while offset + 8 <= len(data):
        chunk_id = data[offset : offset + 4]
        chunk_size = int.from_bytes(data[offset + 4 : offset + 8], "little")
        if chunk_id == b"fmt ":
            return data[offset + 8 : offset + 10] == b"\x01\x00"  # PCM 编码
        offset += 8 + chunk_size + (chunk_size & 1)
    return False


def _wav_sample_rate(data: bytes) -> int:
    offset = 12
    while offset + 8 <= len(data):
        chunk_id = data[offset : offset + 4]
        chunk_size = int.from_bytes(data[offset + 4 : offset + 8], "little")
        if chunk_id == b"fmt ":
            return int.from_bytes(data[offset + 12 : offset + 16], "little")
        offset += 8 + chunk_size + (chunk_size & 1)
    raise RuntimeError("WAV 头解析失败：缺 fmt 块")


_transcriber: ASRTranscriber | None = None


def get_transcriber() -> ASRTranscriber:
    global _transcriber
    if _transcriber is None:
        _transcriber = ASRTranscriber(get_settings())
    return _transcriber
