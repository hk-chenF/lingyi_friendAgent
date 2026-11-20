# A/B 对比样本：同一段对话文本，两种模型+音色，均走新 instruction + 文本清洗管线
import asyncio
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.join(HERE, "..", "backend")
sys.path.insert(0, BACKEND)
os.chdir(BACKEND)  # Settings 按 ../.env 相对路径读取

from app.config import Settings  # noqa: E402
from app.tts.synthesizer import TTSSynthesizer  # noqa: E402

TEXT = (
    "你回来啦～😊 *凑过去轻声问* 今天**累坏了吧**？我一直等着你呢。\n"
    "来，先坐下，汤要趁热喝。\n"
    "慢慢说给我听，今天都发生了什么？不管多小的事，我都想听。"
)
PLUS_VOICE = "qwen-audio-3.1-tts-plus-lingyi-af5a107ca8e44b39a3bca8e0f3495b62"


async def main():
    base = Settings()
    variants = {
        "sample-a-flash.wav": base,
        "sample-b-plus.wav": Settings(
            tts_model="qwen-audio-3.1-tts-plus", tts_voice_lingyi=PLUS_VOICE
        ),
    }
    for name, st in variants.items():
        audio = await TTSSynthesizer(st).synthesize(TEXT)
        path = os.path.join(HERE, name)
        with open(path, "wb") as f:
            f.write(audio)
        print(f"{name}: {len(audio)} bytes, {round((len(audio)-44)/48000, 1)}s")


asyncio.run(main())
