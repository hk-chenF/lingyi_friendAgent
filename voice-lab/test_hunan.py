# 临时验证脚本：龙安欢 + 湖南话指令是否可用；顺带测流式首块延迟与 RIFF 头
import asyncio
import base64
import json
import time

import httpx

ENV_PATH = r"D:\ProgramFile\learn\projectSpace\.env"
SYNTH_PATH = "/api/v1/services/audio/tts/SpeechSynthesizer"
TEXT = "你回来啦。今天外面好热，我给你倒了杯冰水，快坐下歇歇，跟我说说今天都干什么了。"


def load_env() -> dict[str, str]:
    env: dict[str, str] = {}
    with open(ENV_PATH, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


async def synth(env: dict, voice: str, instruction: str | None, out: str) -> None:
    payload = {
        "model": env["APP_TTS_MODEL"],
        "input": {"text": TEXT, "voice": voice, "format": "wav", "sample_rate": 24000},
    }
    if instruction:
        payload["input"]["instruction"] = instruction
    headers = {
        "Authorization": f"Bearer {env['APP_TTS_API_KEY']}",
        "Content-Type": "application/json",
        "X-DashScope-SSE": "enable",
    }
    url = env["APP_TTS_ENDPOINT"].rstrip("/") + SYNTH_PATH
    audio = bytearray()
    t0 = time.time()
    first: float | None = None
    n = 0
    async with (
        httpx.AsyncClient(timeout=httpx.Timeout(180.0)) as client,
        client.stream("POST", url, json=payload, headers=headers) as resp,
    ):
        if resp.status_code != 200:
            body = await resp.aread()
            print(f"[{out}] HTTP {resp.status_code}: {body[:300].decode('utf-8', 'ignore')}")
            return
        async for line in resp.aiter_lines():
            if not line.startswith("data:"):
                continue
            chunk = line[5:].strip()
            if not chunk or chunk == "[DONE]":
                continue
            try:
                obj = json.loads(chunk)
            except json.JSONDecodeError:
                continue
            a = (obj.get("output") or {}).get("audio") or {}
            if a.get("data"):
                b = base64.b64decode(a["data"])
                n += 1
                if first is None:
                    first = time.time() - t0
                    print(f"[{out}] 首块 {first:.2f}s, magic={b[:4]!r}, 块大小={len(b)}")
                audio += b
    if not audio:
        print(f"[{out}] 无音频块返回")
        return
    with open(out, "wb") as f:
        f.write(bytes(audio))
    secs = len(audio) / 48000  # 24kHz 16bit 单声道
    print(f"[{out}] 完成: {secs:.1f}s 音频, {n} 块, 总耗时 {time.time() - t0:.2f}s")


async def main() -> None:
    env = load_env()
    print("=== A: longanhuan_v3.1 + 「用湖南话说」 ===")
    await synth(env, "longanhuan_v3.1", "用湖南话说", "sample-hunan-a.wav")
    print("=== B: longanhuan_v3.1 + 「用长沙话说」 ===")
    await synth(env, "longanhuan_v3.1", "用长沙话说", "sample-hunan-b.wav")


if __name__ == "__main__":
    asyncio.run(main())
