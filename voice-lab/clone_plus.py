# 用 plus 模型重新复刻零一音色（韵律比 flash 更自然），素材 Base64 直传。
# 用法: python clone_plus.py  （Key/端点从 ../.env 的 APP_TTS_* 读取）
import base64
import json
import os
import urllib.request

ENV_PATH = os.path.join(os.path.dirname(__file__), "..", ".env")
env = {}
for line in open(ENV_PATH, encoding="utf-8"):
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        env[k] = v

endpoint = env["APP_TTS_ENDPOINT"].rstrip("/")
key = env["APP_TTS_API_KEY"]
audio_b64 = base64.b64encode(
    open(os.path.join(os.path.dirname(__file__), "lingyi-source.m4a"), "rb").read()
).decode()

body = {
    "model": "voice-enrollment",
    "input": {
        "action": "create_voice",
        "target_model": "qwen-audio-3.1-tts-plus",
        "prefix": "lingyi",
        "audio": f"data:audio/m4a;base64,{audio_b64}",
    },
}
req = urllib.request.Request(
    f"{endpoint}/api/v1/services/audio/tts/customization",
    data=json.dumps(body).encode("utf-8"),
    headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
)
try:
    with urllib.request.urlopen(req, timeout=120) as r:
        print(json.dumps(json.loads(r.read().decode("utf-8")), ensure_ascii=False, indent=2))
except urllib.error.HTTPError as e:
    print("HTTP", e.code, e.read().decode("utf-8", "ignore")[:1000])
