"""Mainland equity/ETF exchange sessions, Shanghai civil dates. Unknown years fail closed."""

from datetime import date, datetime, time, timedelta

from .sources import CN

_NOTICES = {
    2024: "20231226_5733939",
    2025: "20241223_10767108",
    2026: "20251222_10802507",
    2027: "20261223_10841920",
}
CALENDAR = {
    str(year): f"https://www.sse.com.cn/disclosure/announcement/general/c/c_{notice}.shtml"
    for year, notice in _NOTICES.items()
}
_CLOSED = {
    2024: "0101 0209-0217 0404-0406 0501-0505 0610 0915-0917 1001-1007",
    2025: "0101 0128-0204 0404-0406 0501-0505 0531-0602 1001-1008",
    2026: "0101-0103 0215-0223 0404-0406 0501-0505 0619-0621 0925-0927 1001-1007",
    2027: "0101-0103 0205-0213 0403-0405 0501-0505 0609 0915 1001-1007",
}
DAY = timedelta(days=1)
MIN_DATE = date(min(_NOTICES), 1, 1)
MAX_DATE = date(max(_NOTICES), 12, 31)
CHECK_TIME = time(15, 30)


def _closures():
    for year, ranges in _CLOSED.items():
        for span in ranges.split():
            bounds = span.split("-")
            first = date.fromisoformat(str(year) + bounds[0])
            last = date.fromisoformat(str(year) + bounds[-1])
            while first <= last:
                yield first
                first += DAY


HOLIDAYS = frozenset(_closures())


def parse_day(value: str) -> date:
    try:
        day = date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError("日期请使用 YYYY-MM-DD。") from None
    if day.isoformat() != value:
        raise ValueError("日期请使用 YYYY-MM-DD。")
    if not MIN_DATE <= day <= MAX_DATE:
        raise ValueError(f"当前已核验的沪深交易日历为 {MIN_DATE.year}–{MAX_DATE.year} 年。")
    return day


def is_open(day: date) -> bool:
    return MIN_DATE <= day <= MAX_DATE and day.weekday() < 5 and day not in HOLIDAYS


def trading_days(start: str, end: str) -> list[str]:
    day, stop = parse_day(start), parse_day(end)
    if day > stop:
        raise ValueError("开始日不能晚于结束日。")
    days = []
    while day <= stop:
        if is_open(day):
            days.append(day.isoformat())
        day += DAY
    return days


def shift(day: str, delta: int) -> str | None:
    """N sessions before/after day. Return None past known calendar boundaries."""
    d = parse_day(day)
    step = DAY if delta > 0 else -DAY
    remaining = abs(delta)
    while remaining:
        d += step
        if not MIN_DATE <= d <= MAX_DATE:
            return None
        if is_open(d):
            remaining -= 1
    return d.isoformat()


def due_session(at: datetime) -> str:
    d = parse_day(at.date().isoformat())
    if not is_open(d) or at.time() < time(15):
        day = shift(d.isoformat(), -1)
        if not day:
            raise ValueError("此日期之前暂无已核验交易日。")
        return day
    return d.isoformat()


def next_check(at: datetime) -> datetime | None:
    d = at.date()
    if at.time() >= CHECK_TIME:
        d += DAY
    while d <= MAX_DATE:
        if is_open(d):
            return datetime.combine(d, CHECK_TIME, CN)
        d += DAY
    return None
