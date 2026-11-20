# 去表演化对比样本：L=新克制管线（风格基座+平淡情绪提示），M=完全无指令基线
# 均为 G 系统音色 longanhuan_v3.1（生产配置）
# 用法: ../backend/.venv/Scripts/python.exe calm_samples.py
import asyncio
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.join(HERE, "..", "backend")
sys.path.insert(0, BACKEND)
os.chdir(BACKEND)

from app.config import Settings  # noqa: E402
from app.tts.adapter import rewrite_for_speech  # noqa: E402
from app.tts.synthesizer import TTSSynthesizer  # noqa: E402

TEXT = (
    "你回来啦～😊 *凑过去轻声问* 今天**累坏了吧**？我一直等着你呢。\n"
    "来，先坐下，汤要趁热喝。\n"
    "慢慢说给我听，今天都发生了什么？不管多小的事，我都想听。"
)


async def main():
    base = Settings()
    spoken, instruction = await rewrite_for_speech(TEXT, base)
    print(f"台词: {spoken}\n指令: {instruction}\n")

    # L：生产路径（风格基座 + 平淡情绪提示）
    audio = await TTSSynthesizer(base).synthesize(spoken, instruction=instruction)
    with open(os.path.join(HERE, "sample-l-calm.wav"), "wb") as f:
        f.write(audio)
    print(f"sample-l: {round((len(audio)-44)/48000, 1)}s")

    # M：完全无指令（模型裸音色基线）
    plain = Settings(tts_instruction="")
    audio = await TTSSynthesizer(plain).synthesize(spoken, instruction=None)
    with open(os.path.join(HERE, "sample-m-plain.wav"), "wb") as f:
        f.write(audio)
    print(f"sample-m: {round((len(audio)-44)/48000, 1)}s")


asyncio.run(main())
