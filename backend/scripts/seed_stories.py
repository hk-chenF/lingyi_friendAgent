r"""故事正典种子脚本：把 md 故事文件向量化写入 embeddings 表（全量替换）。

用法（CMD，backend 目录下，已激活 Python 环境）：
  python scripts\seed_stories.py --user 你的用户名 --file seeds\lingyi-stories.md

- 每条以「## 」开头的条目 = 一个向量切片（标题 + 正文整体入库）；
- 「## 」之前的文件头（说明注释）不入库；
- 幂等：先删该用户旧故事行（conversation_id IS NULL）再插入，
  文件是唯一正典，重跑即覆盖；对话片段行不受影响；
- 依赖 embedding 已配置（.env 的 ZHIPU_API_KEY / DASHSCOPE_API_KEY）。
"""

import argparse
import asyncio
import sys
from pathlib import Path

# 独立脚本入口：把 backend/ 加入模块搜索路径（app 包在其下）
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select

from app.core.memory.episodic import PgVectorEpisodicMemory
from app.db.session import SessionLocal
from app.llm.embeddings import get_embedder
from app.models import User


def parse_stories(path: Path) -> tuple[list[str], int]:
    """解析故事文件 → (切片列表, 跳过的空条目数)。

    「## 」之前的内容忽略；标题 + 正文拼成一个切片（标题保留，便于检索命中）。
    """
    entries: list[str] = []
    skipped = 0
    title: str | None = None
    body: list[str] = []

    def flush() -> None:
        nonlocal skipped
        if title is None:
            return
        text = "\n".join(body).strip()
        if text:
            entries.append(f"{title}\n{text}")
        else:
            skipped += 1

    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            flush()
            title, body = line[3:].strip(), []
        elif title is not None:
            body.append(line)
    flush()
    return entries, skipped


async def main() -> int:
    parser = argparse.ArgumentParser(description="故事正典种子：md 文件 → embeddings 表")
    parser.add_argument("--user", required=True, help="用户名（故事记忆按用户隔离）")
    parser.add_argument("--file", required=True, help="故事 md 文件路径")
    args = parser.parse_args()

    path = Path(args.file)
    if not path.is_file():
        print(f"[错误] 文件不存在：{path}")
        return 1
    entries, skipped = parse_stories(path)
    if not entries:
        print("[错误] 没有解析到任何「## 」开头的条目")
        return 1

    try:
        embedder = get_embedder()
    except RuntimeError as exc:
        print(f"[错误] embedding 配置错误：{exc}")
        return 1
    if not embedder.available:
        print("[错误] embedding 未启用：.env 需配置 ZHIPU_API_KEY 或 DASHSCOPE_API_KEY")
        return 1

    async with SessionLocal() as db:
        user_id = await db.scalar(select(User.id).where(User.username == args.user))
        if user_id is None:
            print(f"[错误] 用户不存在：{args.user}")
            return 1
        try:
            written = await PgVectorEpisodicMemory(db, embedder).replace_stories(
                user_id=user_id, entries=entries
            )
            await db.commit()
        except Exception as exc:  # embedding 调用 / 数据库写入失败：不提交，旧故事保持原样
            print(f"[错误] 写入失败（未提交）：{exc}")
            return 1

    print(f"[完成] 写入 {written} 条故事（用户：{args.user}，来源：{path.name}）")
    if skipped:
        print(f"[提示] 跳过 {skipped} 条没有正文的空条目")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
