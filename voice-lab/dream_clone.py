# 梦想音色复刻：lingyi-source.m4a（用户梦想音色）直接 atempo 变速 → 一次复刻
# 台词与指令和 H/I 样本完全一致，保证可公平对比。
# 用法: ../backend/.venv/Scripts/python.exe dream_clone.py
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
os.chdir(BACKEND)

from app.config import Settings  # noqa: E402
from app.tts.synthesizer import TTSSynthesizer  # noqa: E402

TEMPO = 1.4
# 与 sample-h / sample-i 完全相同的改编台词（casual_clone.py 运行日志）
SPOKEN = (
    "你回来啦。今天累坏了吧？我一直等着你呢。来，先坐下，汤趁热喝。"
    "慢慢说给我听，今天都发生啥了？不管多小的事，我都想听。"
)
EMOTION = "开头轻快带笑迎接，问到累时放软放缓，吩咐喝汤干脆些，结尾温柔带点好奇等他开口，整体气质柔软惹人怜"


def ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    pkg_root = os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Packages")
    for d in os.listdir(pkg_root):
        if d.lower().startswith("gyan.ffmpeg"):
            for sub in os.listdir(os.path.join(pkg_root, d)):
                cand = os.path.join(pkg_root, d, sub, "bin", "ffmpeg.exe")
                if os.path.exists(cand):
                    return cand
    raise SystemExit("找不到 ffmpeg")


async def main():
    base = Settings()

    # 1) 源文件变速（m4a → 24kHz 16bit 单声道 wav，复刻素材规格）
    fast = os.path.join(HERE, "material-source-fast.wav")
    if not os.path.exists(fast):
        subprocess.run(
            [ffmpeg(), "-y", "-i", os.path.join(HERE, "lingyi-source.m4a"),
             "-filter:a", f"atempo={TEMPO}", "-ar", "24000", "-ac", "1", fast],
            check=True, capture_output=True,
        )
    data = open(fast, "rb").read()
    print(f"变速素材: {round((len(data)-44)/48000, 1)}s ({TEMPO}x)")

    # 2) 一次复刻（prefix ≤10 字符）
    body = {
        "model": "voice-enrollment",
        "input": {
            "action": "create_voice",
            "target_model": base.tts_model,
            "prefix": "lydream",
            "audio": f"data:audio/wav;base64,{base64.b64encode(data).decode()}",
        },
    }
    req = urllib.request.Request(
        f"{base.tts_endpoint.rstrip('/')}/api/v1/services/audio/tts/customization",
        data=json.dumps(body).encode("utf-8"),
        headers={"Authorization": f"Bearer {base.tts_api_key}",
                 "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            new_voice = json.loads(r.read().decode("utf-8"))["output"]["voice_id"]
    except urllib.error.HTTPError as e:
        print("enroll HTTP", e.code, e.read().decode("utf-8", "ignore")[:500])
        raise SystemExit(1)
    print("新复刻音色 ID:", new_voice)

    # 3) 同款台词+指令合成 sample-j
    audio = await TTSSynthesizer(Settings(tts_voice_lingyi=new_voice)).synthesize(
        SPOKEN, instruction=f"{base.tts_style_base}；{EMOTION}"
    )
    with open(os.path.join(HERE, "sample-j-dream-clone.wav"), "wb") as f:
        f.write(audio)
    print(f"sample-j: {round((len(audio)-44)/48000, 1)}s")


asyncio.run(main())
