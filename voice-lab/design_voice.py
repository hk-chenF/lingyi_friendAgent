# 音色设计实验：用文字描述生成"m4a 楚楚可怜音质 + G 自然说话方式"的候选音色
# 用法: ../backend/.venv/Scripts/python.exe design_voice.py
import asyncio
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.join(HERE, "..", "backend")
sys.path.insert(0, BACKEND)
os.chdir(BACKEND)

from app.config import Settings  # noqa: E402
from app.tts.synthesizer import TTSSynthesizer  # noqa: E402

VOICE_PROMPT = (
    "二十多岁的年轻女性，音色柔软细腻、清亮中带一点清凉感，"
    "语气里有淡淡的忧郁和楚楚可怜的柔弱感，惹人怜爱；"
    "说话方式像日常聊天一样随意自然，绝不是朗诵腔，"
    "语速中等偏快、有自然起伏，咬字清晰放松，"
    "温柔中带一点俏皮和理智，像亲密的恋人在耳边发语音消息。"
)
PREVIEW_TEXT = (
    "你回来啦。今天累坏了吧？我一直等着你呢。"
    "来，先坐下，汤趁热喝。慢慢说给我听，今天都发生啥了？"
)
PREFIX = "lysoft"
SPOKEN = PREVIEW_TEXT + "不管多小的事，我都想听。"
EMOTION = (
    "开头轻快带笑迎接，问到累时放软放缓，吩咐喝汤干脆些，"
    "结尾温柔带点好奇等他开口，整体气质柔软惹人怜"
)


def post(body: dict, key: str, url: str) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        print("HTTP", e.code, e.read().decode("utf-8", "ignore")[:500])
        raise SystemExit(1)


async def main():
    base = Settings()
    url = base.tts_endpoint.rstrip("/") + "/api/v1/services/audio/tts/customization"

    # 1) 创建设计音色
    out = post(
        {
            "model": "voice-enrollment",
            "input": {
                "action": "create_voice",
                "target_model": base.tts_model,
                "voice_prompt": VOICE_PROMPT,
                "preview_text": PREVIEW_TEXT,
                "prefix": PREFIX,
                "language_hints": ["zh"],
            },
            "parameters": {"sample_rate": 24000, "response_format": "wav"},
        },
        base.tts_api_key,
        url,
    )
    vid = out["output"]["voice_id"]
    print("设计音色 ID:", vid)
    preview = (out["output"].get("preview_audio") or {}).get("data")
    if preview:
        p = os.path.join(HERE, "sample-k-preview.wav")
        with open(p, "wb") as f:
            f.write(base64.b64decode(preview))
        print(f"预览音频: {p} ({round(os.path.getsize(p)/48000, 1)}s)")

    # 2) 设计音色可能要过审核（DEPLOYING→OK），合成重试等待
    synth = TTSSynthesizer(Settings(tts_voice_lingyi=vid))
    instruction = f"{base.tts_style_base}；{EMOTION}"
    for attempt in range(8):
        try:
            audio = await synth.synthesize(SPOKEN, instruction=instruction)
            dst = os.path.join(HERE, "sample-k-designed.wav")
            with open(dst, "wb") as f:
                f.write(audio)
            print(f"sample-k: {round((len(audio)-44)/48000, 1)}s")
            return
        except RuntimeError as exc:
            print(f"第{attempt+1}次合成未就绪: {str(exc)[:120]}")
            time.sleep(15)
    print("音色长时间未就绪，稍后可重跑本脚本第2步")


asyncio.run(main())
