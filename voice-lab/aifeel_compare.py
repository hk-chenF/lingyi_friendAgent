# AI 感对比实验：当前定版音色 vs lycute1/lycute2（干净素材复刻、3.1-flash），× 24k/48k 采样率
# 用法: python3 ai感对比.py
import base64
import json
import os

import httpx

HERE = os.path.dirname(os.path.abspath(__file__))
cfg = {}
with open(os.path.join(HERE, "..", ".env"), encoding="utf-8") as f:
    for line in f:
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            cfg[k.strip()] = v.strip()

KEY = cfg["APP_TTS_API_KEY"]
ENDPOINT = cfg["APP_TTS_ENDPOINT"].rstrip("/")
OUT = os.path.join(HERE, "cute", "aifeel")
os.makedirs(OUT, exist_ok=True)

VOICE_FINAL = "qwen-audio-3.0-tts-plus-vd-bailian-03f09d9eac9b4853b9a2a05672e9ef6b"
VOICE_LYCUTE1 = "qwen-audio-3.1-tts-flash-lycute1-119825696a87445d917194dbeb2f00c3"  # 干净人声原速
VOICE_LYCUTE2 = "qwen-audio-3.1-tts-flash-lycute2-c0bbe01591084aacb02fb7a7cd8d61f9"  # 干净人声 1.4x

# 多句、有情绪起伏的自然口语（更易听出韵律是否僵硬）
TEXT = ("你回来啦？快进来快进来，外面冷不冷呀？跟你说哦，今天发生了一件特别好笑的事，"
        "等我讲给你听！先喝口水嘛，慢点说，我不急。")


def synth(model: str, voice: str, sr: int, out: str) -> bool:
    payload = {"model": model, "input": {"text": TEXT, "voice": voice, "format": "wav", "sample_rate": sr}}
    headers = {"Authorization": f"Bearer {KEY}", "Content-Type": "application/json", "X-DashScope-SSE": "enable"}
    audio = bytearray()
    try:
        with httpx.stream("POST", f"{ENDPOINT}/api/v1/services/audio/tts/SpeechSynthesizer",
                          json=payload, headers=headers, timeout=180.0) as resp:
            if resp.status_code != 200:
                print(f"  [HTTP {resp.status_code}] {resp.read().decode('utf-8','ignore')[:200]}")
                return False
            for line in resp.iter_lines():
                if not line.startswith("data:"):
                    continue
                chunk = line[5:].strip()
                if not chunk or chunk == "[DONE]":
                    continue
                try:
                    obj = json.loads(chunk)
                except json.JSONDecodeError:
                    continue
                data = (obj.get("output") or {}).get("audio", {}).get("data")
                if data:
                    audio += base64.b64decode(data)
    except Exception as exc:
        print(f"  [异常] {exc}")
        return False
    if not audio:
        print("  [空音频]")
        return False
    with open(out, "wb") as f:
        f.write(audio)
    print(f"  -> {os.path.basename(out)}  {round((len(audio) - 44) / 48000, 1)}s")
    return True


CASES = [
    ("final-plus-24k", "qwen-audio-3.0-tts-plus", VOICE_FINAL, 24000),
    ("final-plus-48k", "qwen-audio-3.0-tts-plus", VOICE_FINAL, 48000),
    ("lycute1-flash-24k", "qwen-audio-3.1-tts-flash", VOICE_LYCUTE1, 24000),
    ("lycute1-flash-48k", "qwen-audio-3.1-tts-flash", VOICE_LYCUTE1, 48000),
    ("lycute2-flash-24k", "qwen-audio-3.1-tts-flash", VOICE_LYCUTE2, 24000),
    ("lycute2-flash-48k", "qwen-audio-3.1-tts-flash", VOICE_LYCUTE2, 48000),
]

for name, model, voice, sr in CASES:
    print(f"{name}（{model} @{sr}Hz）:")
    synth(model, voice, sr, os.path.join(OUT, f"{name}.wav"))
