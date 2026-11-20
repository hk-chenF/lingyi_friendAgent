"""主动呼唤调度器(方案文档 §1.3)。

不引 APScheduler,按 BackgroundRunner 同款风格自写 asyncio 循环,随 lifespan
启停。每 tick 做两件事:

    ① 发呼:当前本地时间命中时间窗时,遍历活跃用户逐个判断
       (每日上限 / 已有 pending / window_key 幂等 / jitter 触发时刻),
       命中则调 tasks.proactive.generate_proactive_invitation;
    ② 过期清扫:pending 超过 expires_at → 置 expired、删会话,只留记录。

单实例部署无需分布式锁:unique(user_id, window_key) 已保证重启/重复 tick 幂等。
"""

import asyncio
import contextlib
import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db.session import SessionLocal
from app.jobs.holidays import parse_holiday_rules, parse_holiday_window, resolve_holidays
from app.models import Persona, ProactiveInvitation, User

logger = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class ProactiveWindow:
    """一个主动呼唤时间窗。days 用 ISO 星期(1=周一 … 7=周日)。"""

    name: str
    days: tuple[int, ...]
    start: time
    end: time
    scene: str  # 喂给 LLM 的场景基调


# 默认时间窗(贴合零一人设:咖啡师、青梅竹马的女朋友;具体内容按性格自由发挥)
DEFAULT_WINDOWS: tuple[ProactiveWindow, ...] = (
    ProactiveWindow(
        "weekday_lunch",
        (1, 2, 3, 4, 5),
        time(12, 0),
        time(13, 20),
        "工作日午间休息时间,他可能刚忙完一上午,正在吃饭或者想歇口气",
    ),
    ProactiveWindow(
        "weekday_tea",
        (1, 2, 3, 4, 5),
        time(15, 0),
        time(16, 30),
        "工作日下午茶时间,你在咖啡店当班,店里不太忙",
    ),
    ProactiveWindow(
        "weekday_evening",
        (1, 2, 3, 4, 5),
        time(19, 0),
        time(21, 0),
        "工作日晚间,他应该下班了,一天里最放松的时候",
    ),
    ProactiveWindow(
        "weekend_morning",
        (6, 7),
        time(9, 30),
        time(11, 0),
        "周末早上,不用上班,懒洋洋的早晨时光",
    ),
    ProactiveWindow(
        "night_care",
        (1, 2, 3, 4, 5, 6, 7),
        time(22, 0),
        time(23, 0),
        "夜深了,该准备休息的时间,你想催他早点睡",
    ),
)


def parse_windows(raw: str | None) -> tuple[ProactiveWindow, ...]:
    """APP_PROACTIVE_WINDOWS(JSON)→ 窗口列表;未配置/解析失败回退默认。"""
    if not raw:
        return DEFAULT_WINDOWS
    try:
        items: list[dict[str, Any]] = json.loads(raw)
        windows = tuple(
            ProactiveWindow(
                name=str(item["window"]),
                days=tuple(int(d) for d in item["days"]),
                start=time.fromisoformat(str(item["start"])),
                end=time.fromisoformat(str(item["end"])),
                scene=str(item.get("scene", "")),
            )
            for item in items
        )
        return windows or DEFAULT_WINDOWS
    except (json.JSONDecodeError, KeyError, TypeError, ValueError):
        logger.exception("proactive_windows_parse_failed_fallback_default")
        return DEFAULT_WINDOWS


def match_windows(
    windows: tuple[ProactiveWindow, ...], now_local: datetime
) -> list[ProactiveWindow]:
    """当前本地时刻命中的窗口(可能为空;不支持跨午夜窗口)。"""
    iso_day = now_local.isoweekday()
    current = now_local.time()
    return [w for w in windows if iso_day in w.days and w.start <= current <= w.end]


def window_key_of(window: ProactiveWindow, now_local: datetime) -> str:
    """如 2026-11-17:weekday_tea——unique(user_id, window_key) 的幂等键。"""
    return f"{now_local.date().isoformat()}:{window.name}"


def compute_fire_at(window: ProactiveWindow, now_local: datetime, user_id: Any) -> datetime:
    """触发时刻 = 窗口开始 + 按 (user, window_key) 确定性打散的分钟偏移。

    用 sha256 而非内置 hash():后者每进程加盐,重启后会漂移。
    jitter = min(30 分钟, 窗口时长一半),避免所有用户同一秒收到消息。
    """
    start = datetime.combine(now_local.date(), window.start, tzinfo=now_local.tzinfo)
    end = datetime.combine(now_local.date(), window.end, tzinfo=now_local.tzinfo)
    duration_minutes = max(0, int((end - start).total_seconds() // 60))
    jitter = min(30, duration_minutes // 2)
    if jitter <= 0:
        return start
    digest = hashlib.sha256(f"{user_id}:{window_key_of(window, now_local)}".encode()).hexdigest()
    return start + timedelta(minutes=int(digest, 16) % (jitter + 1))


def local_day_start_utc(now_local: datetime) -> datetime:
    """本地今日零点(转 UTC),用于每日上限统计。"""
    midnight = datetime.combine(now_local.date(), time(0, 0), tzinfo=now_local.tzinfo)
    return midnight.astimezone(UTC)


async def dispatch_window(
    db: AsyncSession,
    window: ProactiveWindow,
    now_local: datetime,
    settings: Settings,
    *,
    allow_when_pending: bool = False,
) -> int:
    """对命中窗口遍历活跃用户发呼;返回本次实际发出的条数。

    allow_when_pending:节日祝福专用——即使还挂着一条没回的呼唤也要送祝福
    (时效性优先);普通窗口维持「一次只挂一个未回应」的不打扰规则。
    """
    # 延迟导入:tasks.proactive 依赖 builder/gateway,scheduler 只在运行时用到
    from app.jobs.tasks.proactive import generate_proactive_invitation

    window_key = window_key_of(window, now_local)
    day_start = local_day_start_utc(now_local)
    persona = await db.scalar(
        select(Persona).order_by(Persona.is_default.desc(), Persona.created_at.asc()).limit(1)
    )
    if persona is None:
        logger.warning("proactive_skip_no_persona")
        return 0

    users = (await db.scalars(select(User).where(User.is_active.is_(True)))).all()
    sent = 0
    for user in users:
        try:
            if await _already_invited(db, user.id, window_key):
                continue
            if not allow_when_pending and await _has_pending(db, user.id):
                continue
            if await _today_count(db, user.id, day_start) >= settings.proactive_max_per_day:
                continue
            if datetime.now(UTC) < compute_fire_at(window, now_local, user.id).astimezone(UTC):
                continue
            invitation = await generate_proactive_invitation(
                db,
                user_id=user.id,
                persona=persona,
                window_name=window.name,
                window_key=window_key,
                scene=window.scene,
                now_local=now_local,
                settings=settings,
            )
            if invitation is not None:
                sent += 1
        except IntegrityError:
            await db.rollback()  # unique(user_id, window_key) 兜底:并发/重复 tick
        except Exception:
            await db.rollback()
            logger.exception("proactive_dispatch_failed", user=str(user.id), window=window.name)
    return sent


async def _already_invited(db: AsyncSession, user_id: Any, window_key: str) -> bool:
    return (
        await db.scalar(
            select(ProactiveInvitation.id).where(
                ProactiveInvitation.user_id == user_id,
                ProactiveInvitation.window_key == window_key,
            )
        )
        is not None
    )


async def _has_pending(db: AsyncSession, user_id: Any) -> bool:
    """一次只挂一个未回应的呼唤——上次的还没回,这次就不打扰。"""
    return (
        await db.scalar(
            select(ProactiveInvitation.id).where(
                ProactiveInvitation.user_id == user_id,
                ProactiveInvitation.status == "pending",
            )
        )
        is not None
    )


async def _today_count(db: AsyncSession, user_id: Any, day_start: datetime) -> int:
    count = await db.scalar(
        select(func.count(ProactiveInvitation.id)).where(
            ProactiveInvitation.user_id == user_id,
            ProactiveInvitation.sent_at >= day_start,
        )
    )
    return int(count or 0)


async def run_tick(now: datetime | None = None) -> None:
    """一个调度周期:过期清扫 + 命中窗口发呼。可被测试直接调用。"""
    settings = get_settings()
    try:
        tz = ZoneInfo(settings.proactive_timezone)
    except Exception:
        logger.error("proactive_timezone_invalid", tz=settings.proactive_timezone)
        return

    now_utc = (now or datetime.now(UTC)).astimezone(UTC)
    now_local = now_utc.astimezone(tz)
    windows = match_windows(parse_windows(settings.proactive_windows), now_local)

    # ── 节假日祝福:命中节日且处于祝福时段 → 作为最高优先窗口插到最前 ──
    holidays = resolve_holidays(now_local.date(), parse_holiday_rules(settings.proactive_holidays))
    if holidays:
        h_start, h_end = parse_holiday_window(
            settings.proactive_holiday_start, settings.proactive_holiday_end
        )
        if h_start <= now_local.time() <= h_end:
            name = "+".join(h.name for h in holidays)
            windows.insert(
                0,
                ProactiveWindow(
                    name=f"holiday:{name}"[:32],  # window 列 String(32) 兜底截断
                    days=(1, 2, 3, 4, 5, 6, 7),
                    start=h_start,
                    end=h_end,
                    scene="；".join(h.scene for h in holidays),
                ),
            )

    from app.jobs.tasks.proactive import expire_invitations

    async with SessionLocal() as db:
        expired = await expire_invitations(db, now=now_utc)
        if expired:
            logger.info("proactive_expired", count=expired)
        for window in windows:
            sent = await dispatch_window(
                db,
                window,
                now_local,
                settings,
                allow_when_pending=window.name.startswith("holiday"),
            )
            if sent:
                logger.info("proactive_dispatched", window=window.name, sent=sent)


class ProactiveScheduler:
    """随 lifespan 启停的定时循环;APP_PROACTIVE_ENABLED=false 时不启动。"""

    def __init__(self) -> None:
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        settings = get_settings()
        if not settings.proactive_enabled:
            logger.info("proactive_scheduler_disabled")
            return
        if self._task is not None and not self._task.done():
            return  # 已在当前事件循环运行
        self._task = asyncio.create_task(self._loop(), name="proactive-scheduler")
        logger.info(
            "proactive_scheduler_started",
            timezone=settings.proactive_timezone,
            tick_seconds=settings.proactive_tick_seconds,
        )

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _loop(self) -> None:
        settings = get_settings()
        while True:
            try:
                await run_tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("proactive_tick_failed")  # 单轮失败不中断循环
            await asyncio.sleep(settings.proactive_tick_seconds)


proactive_scheduler = ProactiveScheduler()
