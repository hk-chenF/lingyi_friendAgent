"""节假日判定(方案文档 §1.3 的节假日祝福扩展)。

公历固定节日直接按月/日匹配;农历节日(春节/除夕/元宵/端午/七夕/中秋)
经 zhdate 转换匹配。zhdate 未安装时优雅降级:只认公历节日,农历跳过
(与 embedding 未配 Key 时的降级风格一致)。

APP_PROACTIVE_HOLIDAYS(JSON)可完整覆盖默认节日表,也可用来加自定义
纪念日(生日/在一起的日子等,公历按月/日,农历按 lunar_month/lunar_day)。
"""

import json
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

import structlog

logger = structlog.get_logger(__name__)

try:
    from zhdate import ZhDate  # type: ignore[import-untyped]  # 纯 Python 库,无 stubs
except ImportError:  # pragma: no cover - 依赖缺失时农历节日降级关闭
    ZhDate = None  # type: ignore[assignment]
    logger.warning("zhdate_missing_lunar_holidays_disabled")


@dataclass(frozen=True, slots=True)
class HolidayRule:
    """一条节日规则:公历用 month/day,农历用 lunar_month/lunar_day,除夕单独判定。"""

    name: str
    scene: str  # 喂给 LLM 的节日场景基调
    month: int | None = None
    day: int | None = None
    lunar_month: int | None = None
    lunar_day: int | None = None
    is_chuxi: bool = False  # 除夕 = 正月初一的前一天(农历腊月天数不定,单独判)


@dataclass(frozen=True, slots=True)
class Holiday:
    name: str
    scene: str


# 默认节日表(农历在前:与公历节日撞车时优先传统节日)
DEFAULT_HOLIDAY_RULES: tuple[HolidayRule, ...] = (
    HolidayRule(
        "除夕",
        "今天是除夕,一年里最重要的团圆夜,家家灯火通明吃年夜饭",
        is_chuxi=True,
    ),
    HolidayRule(
        "春节", "今天是大年初一春节,新的一年开始了,到处是鞭炮和拜年声", lunar_month=1, lunar_day=1
    ),
    HolidayRule(
        "元宵节", "今天是元宵节,新年第一个月圆夜,要吃汤圆看花灯", lunar_month=1, lunar_day=15
    ),
    HolidayRule("端午节", "今天是端午节,要包粽子赛龙舟,记得吃粽子", lunar_month=5, lunar_day=5),
    HolidayRule(
        "七夕", "今天是七夕,中国的情人节,牛郎织女一年一度相会的日子", lunar_month=7, lunar_day=7
    ),
    HolidayRule(
        "中秋节", "今天是中秋节,月圆人团圆的日子,要吃月饼赏月", lunar_month=8, lunar_day=15
    ),
    HolidayRule("元旦", "今天是元旦,公历新年的第一天", month=1, day=1),
    HolidayRule("情人节", "今天是 2 月 14 日情人节,属于恋人的日子", month=2, day=14),
    HolidayRule("愚人节", "今天是 4 月 1 日愚人节,可以调皮一下开个无伤大雅的玩笑", month=4, day=1),
    HolidayRule("劳动节", "今天是五一劳动节,劳动者的节日,适合放松休息", month=5, day=1),
    HolidayRule("520", "今天是 5 月 20 日,谐音「我爱你」的网络情人节", month=5, day=20),
    HolidayRule("儿童节", "今天是六一儿童节,可以像小朋友一样理直气壮地开心一下", month=6, day=1),
    HolidayRule("国庆节", "今天是十一国庆节,举国放假的日子", month=10, day=1),
    HolidayRule("平安夜", "今天是平安夜,苹果和炉火的气息", month=12, day=24),
    HolidayRule("圣诞节", "今天是圣诞节,街头都是圣诞树和彩灯", month=12, day=25),
)


def parse_holiday_rules(raw: str | None) -> tuple[HolidayRule, ...]:
    """APP_PROACTIVE_HOLIDAYS(JSON)→ 规则表;未配置/解析失败回退默认。"""
    if not raw:
        return DEFAULT_HOLIDAY_RULES
    try:
        items: list[dict[str, Any]] = json.loads(raw)
        rules = tuple(
            HolidayRule(
                name=str(item["name"]),
                scene=str(item.get("scene", "")),
                month=item.get("month"),
                day=item.get("day"),
                lunar_month=item.get("lunar_month"),
                lunar_day=item.get("lunar_day"),
                is_chuxi=bool(item.get("is_chuxi", False)),
            )
            for item in items
        )
        return rules or DEFAULT_HOLIDAY_RULES
    except (json.JSONDecodeError, KeyError, TypeError, ValueError):
        logger.exception("proactive_holidays_parse_failed_fallback_default")
        return DEFAULT_HOLIDAY_RULES


def _zhdate_of(day: date) -> Any | None:
    """date → ZhDate(库只收 datetime;未安装时返回 None)。"""
    if ZhDate is None:
        return None
    try:
        return ZhDate.from_datetime(datetime(day.year, day.month, day.day))
    except Exception:  # 超出 zhdate 支持年份(1900~2100)等
        logger.warning("zhdate_convert_failed", day=day.isoformat())
        return None


def resolve_holidays(day: date, rules: tuple[HolidayRule, ...] | None = None) -> list[Holiday]:
    """当天命中的节日(可能多个,如中秋撞国庆;非节日返回空列表)。"""
    rules = rules if rules is not None else DEFAULT_HOLIDAY_RULES
    matched: list[Holiday] = []
    lunar = _zhdate_of(day)
    tomorrow_lunar = _zhdate_of(day + timedelta(days=1))
    for rule in rules:
        if rule.is_chuxi:
            # 除夕:次日是正月初一
            if tomorrow_lunar is not None and (
                tomorrow_lunar.lunar_month == 1
                and tomorrow_lunar.lunar_day == 1
                and not tomorrow_lunar.leap_month
            ):
                matched.append(Holiday(rule.name, rule.scene))
            continue
        if rule.month is not None and rule.day is not None:
            if day.month == rule.month and day.day == rule.day:
                matched.append(Holiday(rule.name, rule.scene))
            continue
        if (
            rule.lunar_month is not None
            and rule.lunar_day is not None
            and lunar is not None
            and lunar.lunar_month == rule.lunar_month
            and lunar.lunar_day == rule.lunar_day
            and not lunar.leap_month  # 闰月不算(如闰七月不过七夕)
        ):
            matched.append(Holiday(rule.name, rule.scene))
    return matched


def parse_holiday_window(start_raw: str, end_raw: str) -> tuple[time, time]:
    """祝福时段配置解析;非法值回退默认 08:30–10:30(早上祝福最应景)。"""
    try:
        start = time.fromisoformat(start_raw)
        end = time.fromisoformat(end_raw)
        if start < end:
            return start, end
    except ValueError:
        pass
    logger.warning(
        "proactive_holiday_window_invalid_fallback_default", start=start_raw, end=end_raw
    )
    return time(8, 30), time(10, 30)
