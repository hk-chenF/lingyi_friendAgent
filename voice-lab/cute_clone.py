# 娇憨可爱音色复刻：Demucs 分离后的干净人声素材 → 两版复刻（原速 / 1.4x 提速）→ 同台词 A/B 样本
# 用法: python3 cute_clone.py
import base64
import json
import os
import sys
import urllib.request

import httpx

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")

# 极简 .env 解析（TTS 专属 Key 只进 .env，不进命令行）
cfg = {}
with open(os.path.join(ROOT, ".env"), encoding="utf-8") as f:
    for line in f:
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            cfg[k.strip()] = v.strip()

KEY = cfg["APP_TTS_API_KEY"]
ENDPOINT = cfg["APP_TTS_ENDPOINT"].rstrip("/")
MODEL = cfg["APP_TTS_MODEL"]
print(f"endpoint={ENDPOINT}  model={MODEL}")


def enroll(action: str, **fields):
    body = {"model": "voice-enrollment", "input": {"action": action, **fields}}
    req = urllib.request.Request(
        f"{ENDPOINT}/api/v1/services/audio/tts/customization",
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        print(f"enroll[{action}] HTTP {e.code}:", e.read().decode("utf-8", "ignore")[:600])
        return None


def synthesize(voice: str, text: str, out: str):
    payload = {
        "model": MODEL,
        "input": {"text": text, "voice": voice, "format": "wav", "sample_rate": 24000},
    }
    headers = {
        "Authorization": f"Bearer {KEY}",
        "Content-Type": "application/json",
        "X-DashScope-SSE": "enable",
    }
    audio = bytearray()
    with httpx.stream("POST", f"{ENDPOINT}/api/v1/services/audio/tts/SpeechSynthesizer",
                      json=payload, headers=headers, timeout=180.0) as resp:
        if resp.status_code != 200:
            body = resp.read().decode("utf-8", "ignore")[:400]
            raise SystemExit(f"合成失败 HTTP {resp.status_code}: {body}")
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
        raise SystemExit("未收到音频块")
    with open(out, "wb") as f:
        f.write(audio)
    print(f"  -> {out} ({round((len(audio) - 44) / 48000, 1)}s)")


# 1) 列出现有音色（best effort，识别当前生产音色）
print("\n== 现有音色 ==")
listed = enroll("list_voices")
voices = []
if listed:
    print(json.dumps(listed, ensure_ascii=False)[:1500])
    voices = (listed.get("output") or {}).get("voices") or []

# 2) 两版素材复刻
CLONES = [
    ("lycute1", "cute/clone-raw-17s.wav", "raw"),
    ("lycute2", "cute/clone-fast-12s.wav", "fast"),
]
new_voices = {}
print("\n== 复刻 ==")
for prefix, src, tag in CLONES:
    audio = open(os.path.join(HERE, src), "rb").read()
    result = enroll(
        "create_voice",
        target_model=MODEL,
        prefix=prefix,
        audio=f"data:audio/wav;base64,{base64.b64encode(audio).decode()}",
    )
    if result and (result.get("output") or {}).get("voice_id"):
        vid = result["output"]["voice_id"]
        new_voices[tag] = vid
        print(f"{tag}: {vid}")
    else:
        print(f"{tag}: 复刻失败")

# 3) 同台词对比样本
T1 = ("你回来啦。今天累坏了吧？我一直等着你呢。来，先坐下，汤趁热喝。"
      "慢慢说给我听，今天都发生啥了？不管多小的事，我都想听。")
T2 = "嗯～你来啦？我刚才还在数着时间等你呢。快跟我说说，今天有没有什么好玩的事呀？"

print("\n== 合成对比样本 ==")
for tag, vid in new_voices.items():
    for tname, text in (("t1", T1), ("t2", T2)):
        synthesize(vid, text, os.path.join(HERE, f"cute/ab-{tag}-{tname}.wav"))
