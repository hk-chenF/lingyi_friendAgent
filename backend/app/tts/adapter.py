"""TTS 配音改编：把书面语回复改编成可自然朗读的口语台词。

为什么需要：LLM 回复常带叙述文字（*凑近轻声问*、「缓缓地说」）与书面语，
直接送 TTS 会读得僵硬。合成前用一次快速 LLM 调用把回复改编成第一人称口语。

不带情绪指令（2026-11-20 A/B 实测：longanhuan_v3.1 无指令裸表现最自然，
任何 instruction——哪怕是「放松平淡不表演」——都会让语调趋向做作浮夸）。

改编失败（超时、JSON 解析失败、网关未配 Key）一律回退原文，
再经 synthesizer 的清洗管线兜底——语音功能不因改编层挂掉。
"""

import asyncio
import json
import re
from typing import Any

import structlog

from app.config import Settings, get_settings
from app.llm.gateway import get_gateway

logger = structlog.get_logger(__name__)

_REWRITE_SYSTEM_PROMPT = """\
你是配音改编助手，为 TTS 准备「日常口语」文本。目标：听起来像一个人随口说出的心里话，\
而不是演员念台词。
把 AI 伴侣的聊天回复改编成配音文本，要求：
1. 删除动作叙述（*凑近*、(笑了笑)、「她轻声说」）、Markdown 记号、emoji；
2. 保持第一人称视角，像说话人自己在想、自己在说，不是在朗诵写好的稿子；
3. 句子短而松，允许不完整句；语气词（呀、啦、呢、嗯）只在真人真会用的地方少量出现，\
不要每句都加，堆语气词会显得做作；
4. 书面词换成口语词：「非常」→「特别」，「发生了什么」→「怎么了」，「疲惫」→「累」；
5. 情感克制：原文的关心、开心保留，但别放大、别加甜度；
6. 保持原意与称呼，不新增事实、不扩写、不加引号；
7. 若整段没有可朗读内容，输出空字符串。
只输出 JSON，格式：{"text": "..."}"""

_JSON_BLOCK = re.compile(r"\{.*\}", re.S)


async def rewrite_for_speech(
    text: str,
    settings: Settings | None = None,
    *,
    user_id: Any = None,
) -> str:
    """返回口语台词；任何失败都回退原文，不向上抛错。"""
    s = settings or get_settings()
    if not s.tts_rewrite_enabled:
        return text
    messages = [
        {"role": "system", "content": _REWRITE_SYSTEM_PROMPT},
        {"role": "user", "content": text},
    ]
    try:
        raw = await asyncio.wait_for(
            get_gateway().acompletion(
                messages, model=s.tts_rewrite_model or None, user_id=user_id
            ),
            timeout=s.tts_rewrite_timeout_seconds,
        )
        match = _JSON_BLOCK.search(raw)
        if match is None:
            raise ValueError(f"改编响应无 JSON：{raw[:100]}")
        spoken = str(json.loads(match.group(0)).get("text") or "").strip()
        if not spoken:
            return text  # 改编出台词为空：退回原文朗读
        logger.info("tts_rewritten", raw_chars=len(text), spoken_chars=len(spoken))
        return spoken
    except Exception as exc:
        logger.warning("tts_rewrite_fallback", error=str(exc))
        return text
