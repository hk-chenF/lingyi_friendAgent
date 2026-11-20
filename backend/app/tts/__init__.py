"""TTS 接入层：配音改编（adapter）+ qwen-audio-tts 专属端点封装（synthesizer）。"""

from app.tts.adapter import rewrite_for_speech
from app.tts.synthesizer import TTSSynthesizer, get_synthesizer

__all__ = ["TTSSynthesizer", "get_synthesizer", "rewrite_for_speech"]
