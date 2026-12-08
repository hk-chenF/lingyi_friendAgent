"""ASR 接入层：百炼 OpenAI 兼容语音识别封装（transcriber）。"""

from app.asr.transcriber import ASRTranscriber, get_transcriber

__all__ = ["ASRTranscriber", "get_transcriber"]