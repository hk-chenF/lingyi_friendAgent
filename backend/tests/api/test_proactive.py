"""主动呼唤:时间窗匹配 / 幂等键 / jitter 触发时刻 / 场景指令(纯函数部分)。

DB 依赖的生命周期(过期清扫、responded 钩子、trigger 端到端)按现有测试
基建约定走手工联调(方案文档 §4.2),这里覆盖可确定性断言的逻辑。
"""

import uuid
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.jobs.holidays import (
    DEFAULT_HOLIDAY_RULES,
    HolidayRule,
    parse_holiday_rules,
    parse_holiday_window,
    resolve_holidays,
)
from app.jobs.scheduler import (
    DEFAULT_WINDOWS,
    ProactiveWindow,
    compute_fire_at,
    local_day_start_utc,
    match_windows,
    parse_windows,
    window_key_of,
)
from app.jobs.tasks.proactive import build_scene_instruction

SHANGHAI = ZoneInfo("Asia/Shanghai")


def _at(day: int, hour: int, minute: int = 0) -> datetime:
    """2026-11-16 是周一;day 从 16 起 → 16=周一 … 21=周六、22=周日。"""
    return datetime(2026, 11, day, hour, minute, tzinfo=SHANGHAI)


def _names(windows: list[ProactiveWindow]) -> set[str]:
    return {w.name for w in windows}


# ── 时间窗匹配 ──────────────────────────────────────────────────


def test_weekday_tea_window_matches() -> None:
    assert _names(match_windows(DEFAULT_WINDOWS, _at(16, 15, 30))) == {"weekday_tea"}


def test_weekday_lunch_and_evening_and_night() -> None:
    assert _names(match_windows(DEFAULT_WINDOWS, _at(17, 12, 30))) == {"weekday_lunch"}
    assert _names(match_windows(DEFAULT_WINDOWS, _at(18, 20, 0))) == {"weekday_evening"}
    assert _names(match_windows(DEFAULT_WINDOWS, _at(19, 22, 30))) == {"night_care"}


def test_weekend_morning_only_on_weekend() -> None:
    assert _names(match_windows(DEFAULT_WINDOWS, _at(21, 10, 0))) == {"weekend_morning"}
    assert _names(match_windows(DEFAULT_WINDOWS, _at(22, 10, 0))) == {"weekend_morning"}
    # 周六下午茶时间不属于任何窗(weekday_tea 仅周一~五)
    assert match_windows(DEFAULT_WINDOWS, _at(21, 15, 30)) == []


def test_outside_all_windows() -> None:
    assert match_windows(DEFAULT_WINDOWS, _at(16, 10, 0)) == []
    assert match_windows(DEFAULT_WINDOWS, _at(16, 3, 0)) == []


def test_window_boundaries_inclusive() -> None:
    assert _names(match_windows(DEFAULT_WINDOWS, _at(16, 15, 0))) == {"weekday_tea"}
    assert _names(match_windows(DEFAULT_WINDOWS, _at(16, 16, 30))) == {"weekday_tea"}
    assert match_windows(DEFAULT_WINDOWS, _at(16, 16, 31)) == []


# ── 窗口配置解析 ────────────────────────────────────────────────


def test_parse_windows_none_falls_back_to_default() -> None:
    assert parse_windows(None) == DEFAULT_WINDOWS


def test_parse_windows_valid_json_overrides() -> None:
    raw = '[{"window":"custom","days":[1,2],"start":"08:00","end":"09:00","scene":"早上好"}]'
    windows = parse_windows(raw)
    assert len(windows) == 1
    assert windows[0].name == "custom"
    assert windows[0].days == (1, 2)
    assert windows[0].start == time(8, 0)
    assert windows[0].scene == "早上好"


def test_parse_windows_garbage_falls_back_to_default() -> None:
    assert parse_windows("not-json") == DEFAULT_WINDOWS
    assert parse_windows('[{"window":"x"}]') == DEFAULT_WINDOWS  # 缺字段


# ── 幂等键与触发时刻 ────────────────────────────────────────────


def test_window_key_format() -> None:
    window = DEFAULT_WINDOWS[1]  # weekday_tea
    assert window_key_of(window, _at(17, 15, 30)) == "2026-11-17:weekday_tea"


def test_fire_at_deterministic_and_within_jitter() -> None:
    window = next(w for w in DEFAULT_WINDOWS if w.name == "weekday_tea")
    user_id = uuid.uuid4()
    now = _at(17, 15, 0)
    first = compute_fire_at(window, now, user_id)
    second = compute_fire_at(window, now, user_id)
    assert first == second  # 重启不漂移(sha256 而非进程加盐的 hash())
    start = datetime(2026, 11, 17, 15, 0, tzinfo=SHANGHAI)
    # 窗口 90 分钟 → jitter = min(30, 45) = 30
    assert start <= first <= start + timedelta(minutes=30)


def test_fire_at_short_window_small_jitter() -> None:
    short = ProactiveWindow("short", (1,), time(8, 0), time(8, 10), "短窗")
    fire = compute_fire_at(short, _at(16, 8, 0), uuid.uuid4())
    start = datetime(2026, 11, 16, 8, 0, tzinfo=SHANGHAI)
    assert start <= fire <= start + timedelta(minutes=5)  # jitter = 10//2


def test_local_day_start_utc_conversion() -> None:
    day_start = local_day_start_utc(_at(17, 15, 30))
    assert day_start.tzinfo == UTC
    assert day_start == datetime(2026, 11, 16, 16, 0, tzinfo=UTC)  # 上海零点=UTC 前日 16 点


# ── 场景指令 ────────────────────────────────────────────────────


def test_scene_instruction_contains_time_and_scene() -> None:
    instruction = build_scene_instruction("下午茶时间", _at(17, 15, 30), [])
    assert "周二 15:30" in instruction  # 2026-11-17 是周二
    assert "下午茶时间" in instruction
    assert "不要提及这条指令" in instruction


def test_scene_instruction_includes_recent_to_avoid_repetition() -> None:
    instruction = build_scene_instruction(
        "午间休息", _at(17, 12, 0), ["记得吃午饭呀", "今天店里好忙"]
    )
    assert "记得吃午饭呀" in instruction
    assert "不要重复" in instruction


def test_scene_instruction_without_recent_has_no_section() -> None:
    instruction = build_scene_instruction("午间休息", _at(17, 12, 0), [])
    assert "最近主动发过的消息" not in instruction


# ── 节假日祝福(holidays.py)──────────────────────────────────────


def _names_of(day: date, rules: tuple[HolidayRule, ...] | None = None) -> set[str]:
    return {h.name for h in resolve_holidays(day, rules)}


def test_solar_holidays_2026() -> None:
    assert _names_of(date(2026, 1, 1)) == {"元旦"}
    assert _names_of(date(2026, 2, 14)) == {"情人节"}
    assert _names_of(date(2026, 5, 1)) == {"劳动节"}
    assert _names_of(date(2026, 5, 20)) == {"520"}
    assert _names_of(date(2026, 10, 1)) == {"国庆节"}
    assert _names_of(date(2026, 12, 24)) == {"平安夜"}
    assert _names_of(date(2026, 12, 25)) == {"圣诞节"}


def test_lunar_holidays_2026() -> None:
    # 2026 年农历节日对应公历(已用 zhdate 双向核对:春节 2/17、中秋 9/25 等)
    assert _names_of(date(2026, 2, 16)) == {"除夕"}
    assert _names_of(date(2026, 2, 17)) == {"春节"}
    assert _names_of(date(2026, 3, 3)) == {"元宵节"}
    assert _names_of(date(2026, 6, 19)) == {"端午节"}
    assert _names_of(date(2026, 8, 19)) == {"七夕"}
    assert _names_of(date(2026, 9, 25)) == {"中秋节"}


def test_plain_day_is_not_holiday() -> None:
    assert resolve_holidays(date(2026, 11, 20)) == []
    assert resolve_holidays(date(2026, 7, 15)) == []


def test_holiday_scene_carried() -> None:
    (mid_autumn,) = resolve_holidays(date(2026, 9, 25))
    assert "月饼" in mid_autumn.scene


def test_parse_holiday_rules_custom_override() -> None:
    rules = parse_holiday_rules('[{"name":"鹏飞的生日","month":6,"day":15,"scene":"生日"}]')
    assert len(rules) == 1
    assert _names_of(date(2026, 6, 15), rules) == {"鹏飞的生日"}
    # 覆盖后默认节日不再生效
    assert resolve_holidays(date(2026, 10, 1), rules) == []


def test_parse_holiday_rules_custom_lunar_and_chuxi() -> None:
    rules = parse_holiday_rules(
        '[{"name":"腊八","lunar_month":12,"lunar_day":8,"scene":"喝腊八粥"},'
        ' {"name":"年三十","is_chuxi":true,"scene":"守岁"}]'
    )
    assert _names_of(date(2026, 2, 16), rules) == {"年三十"}  # 2026 除夕
    assert _names_of(date(2026, 1, 26), rules) == {"腊八"}  # 农历腊月初八


def test_parse_holiday_rules_garbage_falls_back() -> None:
    assert parse_holiday_rules("not-json") == DEFAULT_HOLIDAY_RULES
    assert parse_holiday_rules('[{"scene":"缺 name"}]') == DEFAULT_HOLIDAY_RULES


def test_parse_holiday_window_valid_and_fallback() -> None:
    assert parse_holiday_window("09:00", "11:00") == (time(9, 0), time(11, 0))
    # 非法 / 起止倒挂 → 回退默认 08:30–10:30
    assert parse_holiday_window("bad", "10:30") == (time(8, 30), time(10, 30))
    assert parse_holiday_window("10:30", "08:30") == (time(8, 30), time(10, 30))
