# 二次复刻实验：
# 1) 用现有克隆音色合成一段"理智+俏皮"口语素材
# 2) ffmpeg atempo 提速到系统音色 G 的自然节奏（~1.4x）
# 3) 用提速素材重新复刻新音色（节奏基因烙进音色）
# 4) 出对比样本 H（旧音色+运行时变速）与 I（新复刻音色原速）
# 用法: ../backend/.venv/Scripts/python.exe casual_clone.py
import asyncio
import base64
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.join(HERE, "..", "backend")
sys.path.insert(0, BACKEND)
os.chdir(BACKEND)  # Settings 按 ../.env 相对路径读取

from app.config import Settings  # noqa: E402
from app.tts.adapter import rewrite_for_speech  # noqa: E402
from app.tts.synthesizer import TTSSynthesizer  # noqa: E402

TEMPO = 1.4  # G(11.8s) vs E(16.8s) 的实测节奏比

MATERIAL_TEXT = (
    "哎，你回来啦？今天有没有吃到什么好吃的呀？"
    "我跟你说，我今天发现了一个特别有意思的小事儿，"
    "就是那种想起来会笑一下的。等下讲给你听，不过你得先猜猜看是什么，猜对有奖哦。"
)
DEMO_TEXT = (
    "你回来啦～😊 *凑过去轻声问* 今天**累坏了吧**？我一直等着你呢。\n"
    "来，先坐下，汤要趁热喝。\n"
    "慢慢说给我听，今天都发生了什么？不管多小的事，我都想听。"
)


def ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    candidates = [
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Links\ffmpeg.exe")
    ]
    # winget 包目录（Links 别名要新 shell 才生效，直接扫包目录兜底）
    pkg_root = os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Packages")
    if os.path.isdir(pkg_root):
        for d in os.listdir(pkg_root):
            if d.lower().startswith("gyan.ffmpeg"):
                for sub in os.listdir(os.path.join(pkg_root, d)):
                    candidates.append(
                        os.path.join(pkg_root, d, sub, "bin", "ffmpeg.exe")
                    )
    for c in candidates:
        if os.path.exists(c):
            return c
    raise SystemExit("找不到 ffmpeg")


def atempo(src: str, dst: str, tempo: float) -> None:
    subprocess.run(
        [ffmpeg(), "-y", "-i", src, "-filter:a", f"atempo={tempo}", dst],
        check=True,
        capture_output=True,
    )


async def main():
    base = Settings()
    synth = TTSSynthesizer(base)

    # 1)+2) 素材合成与变速（已生成过则直接复用，不重复花钱）
    m_path = os.path.join(HERE, "material-raw.wav")
    mf_path = os.path.join(HERE, "material-fast.wav")
    if not os.path.exists(mf_path):
        material = await synth.synthesize(MATERIAL_TEXT)
        with open(m_path, "wb") as f:
            f.write(material)
        print(f"素材原速: {round((len(material)-44)/48000, 1)}s")
        atempo(m_path, mf_path, TEMPO)
    mf = open(mf_path, "rb").read()
    print(f"素材变速({TEMPO}x): {round((len(mf)-44)/48000, 1)}s")

    # 3) 二次复刻
    endpoint = base.tts_endpoint.rstrip("/")
    body = {
        "model": "voice-enrollment",
        "input": {
            "action": "create_voice",
            "target_model": base.tts_model,
            "prefix": "lycasual",
            "audio": f"data:audio/wav;base64,{base64.b64encode(mf).decode()}",
        },
    }
    req = urllib.request.Request(
        f"{endpoint}/api/v1/services/audio/tts/customization",
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {base.tts_api_key}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            result = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        print("enroll HTTP", e.code, e.read().decode("utf-8", "ignore")[:1000])
        raise SystemExit(1)
    new_voice = result["output"]["voice_id"]
    print("新复刻音色 ID:", new_voice)

    # 4) 对比样本：同一段改编台词
    spoken, instruction = await rewrite_for_speech(DEMO_TEXT, base)
    print(f"台词: {spoken}\n指令: {instruction}\n")

    # H：旧音色 + 运行时变速
    audio_h = await synth.synthesize(spoken, instruction=instruction)
    h_raw = os.path.join(HERE, "_h-raw.wav")
    with open(h_raw, "wb") as f:
        f.write(audio_h)
    atempo(h_raw, os.path.join(HERE, "sample-h-clone-atempo.wav"), TEMPO)
    os.remove(h_raw)
    print(f"sample-h: 旧音色+{TEMPO}x 变速, {round((len(audio_h)-44)/48000/TEMPO, 1)}s")

    # I：新复刻音色，原速
    audio_i = await TTSSynthesizer(
        Settings(tts_voice_lingyi=new_voice)
    ).synthesize(spoken, instruction=instruction)
    with open(os.path.join(HERE, "sample-i-casual-clone.wav"), "wb") as f:
        f.write(audio_i)
    print(f"sample-i: 新复刻音色原速, {round((len(audio_i)-44)/48000, 1)}s")


asyncio.run(main())
