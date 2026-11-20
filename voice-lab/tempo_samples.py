# 变速档位对比：bailian 复刻音色（wanghaichao-lingyi 同源）合成一次，
# 本地 atempo 出 1.25 / 1.4 / 1.55 三档，用户定档后写入 .env APP_TTS_SPEED
# 用法: ../backend/.venv/Scripts/python.exe tempo_samples.py
import asyncio
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.join(HERE, "..", "backend")
sys.path.insert(0, BACKEND)
os.chdir(BACKEND)

from app.config import Settings  # noqa: E402
from app.tts.adapter import rewrite_for_speech  # noqa: E402
from app.tts.synthesizer import TTSSynthesizer, apply_speed  # noqa: E402

REPLY = (
    "鹏飞，今天降温了诶，你出门记得多穿点呀。晚上想吃什么？我可以帮你想想菜谱～"
    "对了，你昨天说的那个方案，我后来又想了一下，觉得有个地方可以更聪明一点，等你回来讲给你听。"
)


async def main():
    base = Settings()
    spoken = await rewrite_for_speech(REPLY, base)
    print(f"台词: {spoken}\n")
    # 原速合成一次（关闭变速），再本地拉三档
    raw = await TTSSynthesizer(Settings(tts_speed=1.0)).synthesize(spoken)
    base_s = (len(raw) - 44) / 48000
    print(f"原速: {round(base_s, 1)}s")
    for tempo in (1.25, 1.4, 1.55):
        out = apply_speed(raw, tempo)
        name = f"sample-n-{str(tempo).replace('.', '')}.wav"
        with open(os.path.join(HERE, name), "wb") as f:
            f.write(out)
        print(f"{name}: {round((len(out)-44)/48000, 1)}s")


asyncio.run(main())
