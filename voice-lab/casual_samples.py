# 口语化诊断样本：同一文本走新改编管线（真口语 + 反朗诵腔风格基座），
# 三版对照——flash克隆音色 / plus克隆音色 / flash系统音色（诊断源素材天花板用）。
# 用法: ../backend/.venv/Scripts/python.exe casual_samples.py
import asyncio
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.join(HERE, "..", "backend")
sys.path.insert(0, BACKEND)
os.chdir(BACKEND)  # Settings 按 ../.env 相对路径读取

from app.config import Settings  # noqa: E402
from app.tts.adapter import rewrite_for_speech  # noqa: E402
from app.tts.synthesizer import TTSSynthesizer  # noqa: E402

TEXT = (
    "你回来啦～😊 *凑过去轻声问* 今天**累坏了吧**？我一直等着你呢。\n"
    "来，先坐下，汤要趁热喝。\n"
    "慢慢说给我听，今天都发生了什么？不管多小的事，我都想听。"
)
PLUS_VOICE = "qwen-audio-3.1-tts-plus-lingyi-af5a107ca8e44b39a3bca8e0f3495b62"
SYSTEM_VOICE = "longanhuan_v3.1"


async def main():
    base = Settings()
    spoken, instruction = await rewrite_for_speech(TEXT, base)
    print(f"台词: {spoken}\n指令: {instruction}\n")
    variants = {
        "sample-e-flash-clone.wav": base,
        "sample-f-plus-clone.wav": Settings(
            tts_model="qwen-audio-3.1-tts-plus", tts_voice_lingyi=PLUS_VOICE
        ),
        # 诊断对照组：系统音色（非克隆），若它自然而克隆僵 → 源素材是天花板
        "sample-g-flash-system.wav": Settings(tts_voice_lingyi=SYSTEM_VOICE),
    }
    for name, st in variants.items():
        audio = await TTSSynthesizer(st).synthesize(spoken, instruction=instruction)
        path = os.path.join(HERE, name)
        with open(path, "wb") as f:
            f.write(audio)
        print(f"{name}: {len(audio)} bytes, {round((len(audio)-44)/48000, 1)}s")


asyncio.run(main())
