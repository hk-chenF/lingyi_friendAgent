# 语速/韵律自然度对比：lycute1 × 不同 instruction（念台词 vs 自然聊天）
# 用法: python3 prosody_compare.py
import base64
import json
import os
import sys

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
MODEL = cfg["APP_TTS_MODEL"]
VOICE = cfg["APP_TTS_VOICE_LINGYI"]
OUT = os.path.join(HERE, "cute", "prosody")
os.makedirs(OUT, exist_ok=True)

TEXT = ("今天累不累呀？我跟你说哦，我刚才看到一只特别可爱的小猫，"
        "趴在窗台上晒太阳，尾巴一晃一晃的。你猜它多大？就这么小一只！")

# 变体：None = 当前线上行为（无指令）
CASES = [
    ("a-baseline", None),
    ("b-chat-natural", "用日常聊天的语气自然地说，语速平稳流畅，随意放松，像和朋友说话，不要朗诵腔"),
    ("c-chat-even", "自然口语，整句语速保持均匀一致，不要忽快忽慢，像平常说话一样"),
    ("d-chat-lively", "语气轻快自然，像和熟人闲聊，语速稍快一点，停顿短促自然"),
]


def synth(instruction: str | None, out: str) -> None:
    inp = {"text": TEXT, "voice": VOICE, "format": "wav", "sample_rate": 48000}
    if instruction:
        inp["instruction"] = instruction
    payload = {"model": MODEL, "input": inp}
    headers = {"Authorization": f"Bearer {KEY}", "Content-Type": "application/json", "X-DashScope-SSE": "enable"}
    audio = bytearray()
    with httpx.stream("POST", f"{ENDPOINT}/api/v1/services/audio/tts/SpeechSynthesizer",
                      json=payload, headers=headers, timeout=180.0) as resp:
        if resp.status_code != 200:
            print(f"  [HTTP {resp.status_code}] {resp.read().decode('utf-8', 'ignore')[:300]}")
            return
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
    if not audio:
        print("  [空音频]")
        return
    with open(out, "wb") as f:
        f.write(audio)
    print(f"  -> {os.path.basename(out)}  {round(len(audio) / 96000, 1)}s")


for name, inst in CASES:
    print(f"{name}: {inst or '(无指令·当前线上行为)'}")
    synth(inst, os.path.join(OUT, f"{name}.wav"))
