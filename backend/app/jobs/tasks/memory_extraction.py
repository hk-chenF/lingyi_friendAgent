"""L4 画像事实抽取（技术栈文档 §4.3，策略参考 mem0 开源实现）。

回复完成后异步运行：LLM 从「用户消息 + 伴侣回复」中抽取关于用户的
结构化事实（称呼 / 偏好 / 重要事件 / 人际关系），与既有事实做相似度
去重合并后写 memory_facts。抽取与合并策略拆成纯函数（可单测）。
"""

import json
import uuid
from dataclasses import dataclass
from difflib import SequenceMatcher

import structlog
from sqlalchemy import select

from app.db.session import SessionLocal
from app.llm.gateway import get_gateway
from app.models import MemoryFact, Message

logger = structlog.get_logger(__name__)

FACT_TYPES = {"address", "preference", "event", "relationship"}
_DUPLICATE_RATIO = 0.75  # 同类型内容相似度超过该值视为同一事实
_NEW_FACT_CONFIDENCE = 0.6
_REPEAT_BOOST = 0.1
_MAX_CONFIDENCE = 0.99

_EXTRACT_PROMPT = """\
你是记忆抽取器。从下面的对话片段中抽取关于「用户本人」的长期有效事实，\
写入 AI 伴侣的长期记忆。
只抽稳定的、下次对话仍然成立的信息，按 fact_type 分类：
- address：用户希望的称呼（如「叫我阿明」）
- preference：稳定的喜好与习惯（饮食、作息、喜欢/讨厌的东西）
- event：用户生活里的重要事件（考试、换工作、旅行、宠物生病…）
- relationship：用户的人际关系（家人、朋友、同事、宠物）
每条 content 用一句第三人称中文短句（以「用户」开头）。
忽略：一时情绪、客套话、只在当下成立的内容、关于伴侣 AI 自身的内容。
只输出 JSON 数组（没有可抽取的就输出 []），格式：
[{{"fact_type": "preference", "content": "用户不喜欢吃香菜"}}]

对话片段：
用户：{user_text}
伴侣：{assistant_text}"""


@dataclass(slots=True)
class ExtractedFact:
    fact_type: str
    content: str


def parse_extracted_facts(raw: str) -> list[ExtractedFact]:
    """解析 LLM 输出；容错截取首个 JSON 数组，字段不合法的条目直接丢弃。"""
    start, end = raw.find("["), raw.rfind("]")
    if start == -1 or end <= start:
        return []
    try:
        items = json.loads(raw[start : end + 1])
    except json.JSONDecodeError:
        return []
    facts: list[ExtractedFact] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        fact_type = item.get("fact_type")
        content = item.get("content")
        if fact_type in FACT_TYPES and isinstance(content, str) and content.strip():
            facts.append(ExtractedFact(str(fact_type), content.strip()))
    return facts


def is_duplicate(existing_content: str, new_content: str) -> bool:
    """同类型事实的相似度判定（纯函数，便于单测与调参）。"""
    return (
        SequenceMatcher(None, existing_content, new_content).ratio() >= _DUPLICATE_RATIO
    )


async def extract_profile_facts(
    conversation_id: uuid.UUID,
    user_id: uuid.UUID,
    user_message_id: uuid.UUID,
) -> None:
    async with SessionLocal() as db:
        user_msg = await db.get(Message, user_message_id)
        if user_msg is None:
            return
        latest_assistant = await db.scalar(
            select(Message)
            .where(
                Message.conversation_id == conversation_id,
                Message.role == "assistant",
            )
            .order_by(Message.created_at.desc())
            .limit(1)
        )

        raw = await get_gateway().acompletion(
            [
                {
                    "role": "user",
                    "content": _EXTRACT_PROMPT.format(
                        user_text=user_msg.content,
                        assistant_text=latest_assistant.content if latest_assistant else "（无）",
                    ),
                }
            ],
            user_id=user_id,
            conversation_id=conversation_id,
        )
        extracted = parse_extracted_facts(raw)
        if not extracted:
            return

        existing = list(
            (
                await db.scalars(
                    select(MemoryFact).where(
                        MemoryFact.user_id == user_id,
                        MemoryFact.is_active.is_(True),
                        MemoryFact.fact_type.in_({f.fact_type for f in extracted}),
                    )
                )
            ).all()
        )
        merged = 0
        for fact in extracted:
            match = next(
                (
                    e
                    for e in existing
                    if e.fact_type == fact.fact_type
                    and is_duplicate(e.content, fact.content)
                ),
                None,
            )
            if match is not None:  # 重复出现 → 内容刷新 + 置信度上调
                match.content = fact.content
                match.confidence = min(_MAX_CONFIDENCE, match.confidence + _REPEAT_BOOST)
                merged += 1
            else:
                db.add(
                    MemoryFact(
                        user_id=user_id,
                        fact_type=fact.fact_type,
                        content=fact.content,
                        confidence=_NEW_FACT_CONFIDENCE,
                        source_message_id=user_message_id,
                    )
                )
        await db.commit()
        logger.info(
            "profile_facts_extracted",
            user_id=str(user_id),
            extracted=len(extracted),
            merged=merged,
        )
