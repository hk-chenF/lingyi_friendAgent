# 用法: python tts_stream.py <文本文件> <输出wav> <音色> [instruction]
# Key 从环境变量 DASHSCOPE_KEY 读取，不落盘
import base64
import json
import os
import sys
import urllib.request

API = "https://llm-t4uw991kzquqjyv8.cn-beijing.maas.aliyuncs.com/api/v1/services/audio/tts/SpeechSynthesizer"

text = open(sys.argv[1], encoding="utf-8").read().strip()
out = sys.argv[2]
voice = sys.argv[3] if len(sys.argv) > 3 else "qwen-audio-3.0-tts-plus-vd-bailian-03f09d9eac9b4853b9a2a05672e9ef6b"
instruction = sys.argv[4] if len(sys.argv) > 4 else None

inp = {"text": text, "voice": voice, "format": "wav", "sample_rate": 24000}
if instruction:
    inp["instruction"] = instruction

body = {"model": "qwen-audio-3.0-tts-plus", "input": inp}
req = urllib.request.Request(
    API,
    data=json.dumps(body).encode("utf-8"),
    headers={
        "Authorization": "Bearer " + os.environ["DASHSCOPE_KEY"],
        "Content-Type": "application/json",
        "X-DashScope-SSE": "enable",
    },
)

audio = bytearray()
url = None
with urllib.request.urlopen(req, timeout=120) as r:
    for raw in r:
        line = raw.decode("utf-8", "ignore").strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if not payload or payload == "[DONE]":
            continue
        try:
            obj = json.loads(payload)
        except json.JSONDecodeError:
            continue
        a = (obj.get("output") or {}).get("audio") or {}
        if a.get("data"):
            audio += base64.b64decode(a["data"])
        if a.get("url"):
            url = a["url"]

if audio:
    open(out, "wb").write(bytes(audio))
    print(f"streamed_bytes={len(audio)}")
elif url:
    urllib.request.urlretrieve(url, out)
    print(f"downloaded_from_url={url[:80]}")
else:
    print("NO_AUDIO_RETURNED")
    sys.exit(1)
