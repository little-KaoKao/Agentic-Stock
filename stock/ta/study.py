"""Descriptive, confirmation-aware teaching examples. Never interpreted as tradable fills."""

from __future__ import annotations

from bisect import bisect_right
from decimal import Decimal
from itertools import pairwise
from statistics import median

from .levels import projected
from .series import integer

LABELS = {
    "ema_up": "EMA 13 上穿 21",
    "ema_down": "EMA 13 下穿 21",
    "macd_up": "DIF 上穿 DEA",
    "macd_down": "DIF 下穿 DEA",
    "bull_divergence": "低点与 DIF 底背离候选",
    "bear_divergence": "高点与 DIF 顶背离候选",
    "support": "两低点支撑线",
    "resistance": "两高点压力线",
}


def _signals(result, cutoff, known_dates):
    """Generate at the first bar the whole condition is known, never backdate to a low."""
    series = result["indicators"]
    for prefix, x, y, text in (
        ("ema", "ema13", "ema21", "EMA 13 与 21 的差"),
        ("macd", "dif", "dea", "DIF 与 DEA 的差"),
    ):
        a, b = series[x], series[y]
        for i in range(1, len(known_dates)):
            if known_dates[i] > cutoff:
                break
            if None in (a[i], a[i - 1], b[i], b[i - 1]):
                continue
            prev, now = a[i - 1] - b[i - 1], a[i] - b[i]
            if prev <= 0 < now or prev >= 0 > now:
                key = prefix + ("_up" if now > 0 else "_down")
                reason = f"{text}由 {prev:+.5g} 变为 {now:+.5g}。"
                yield key, i, reason, None
    for side, category, divergence in (
        ("support", "low", "bull_divergence"),
        ("resistance", "high", "bear_divergence"),
    ):
        for a, b in pairwise(result["pivots"][category]):
            i = b["confirmed_i"]
            if known_dates[i] > cutoff:
                break
            dates = f"{a['date']} 的 {a['price']:.6g} 与 {b['date']} 的 {b['price']:.6g}"
            yield side, i, f"连接 {dates}，第二点已确认。", [a, b]
            first, second = series["dif"][a["i"]], series["dif"][b["i"]]
            if first is None or second is None:
                continue
            prices = b["price"] - a["price"]
            fired = prices < 0 and second > first if category == "low" else prices > 0 and second < first
            if fired:
                reason = f"比较 {dates}，同期 DIF 由 {first:.5g} 变为 {second:.5g}，方向相反。"
                yield divergence, i, reason, None


def _observation(key, i, reason, anchors, bars, dates, known_dates, horizon):
    # A later release can make the next row earlier than the actual publication.
    # Start counting strictly after the confirmation day instead of backfilling it.
    start = bisect_right(dates, known_dates[i])
    end = start + horizon - 1
    close = bars[i]["close"]
    event = {
        "date": dates[i],
        "confirmed": known_dates[i],
        "reason": reason,
        "close": close,
        "end_date": None,
        "change_pct": None,
    }
    if end < len(dates):
        event["end_date"] = dates[end]
        event["change_pct"] = (bars[end]["close"] / close - 1) * 100
    if anchors:
        event["invalid_date"] = None
        for j in range(i, min(end + 1, len(dates))):
            value = projected(anchors, j)
            price = Decimal(str(bars[j]["close"]))
            if (key == "support" and price < value) or (key == "resistance" and price > value):
                event["invalid_date"] = dates[j]
                break
    return event


def summarize(result, horizon=5):
    """Historical coincidences over overlapping windows. Counts are not independent trials."""
    horizon = integer(horizon, "观察根数", 1, 60)
    cutoff = result["freeze"] or result["asof"]
    bars = result["bars"]
    dates = [b["date"] for b in bars]
    known_dates = []
    known = ""
    for b in bars:
        known = max(known, b["available_date"])
        known_dates.append(known)
    events = {name: [] for name in LABELS}
    for key, i, reason, anchors in _signals(result, cutoff, known_dates):
        event = _observation(key, i, reason, anchors, bars, dates, known_dates, horizon)
        events[key].append(event)
    rows = []
    for key, label in LABELS.items():
        samples = events[key]
        complete = [event for event in samples if event["end_date"]]
        changes = [event["change_pct"] for event in complete]
        row = {
            "key": key,
            "label": label,
            "count": len(samples),
            "complete": len(complete),
            "pending": len(samples) - len(complete),
            "rising": sum(value > 0 for value in changes),
            "falling": sum(value < 0 for value in changes),
            "flat": sum(value == 0 for value in changes),
            "median_pct": median(changes) if changes else None,
            "latest": samples[-1] if samples else None,
            "latest_complete": complete[-1] if complete else None,
        }
        if key in ("support", "resistance"):
            row["invalidated"] = sum(bool(event["invalid_date"]) for event in complete)
        rows.append(row)
    unit = "周" if result["period"] == "week" else "日"
    price = result["price_label"] if result["kind"] == "nav" else "收盘价"
    note = (
        f"按确认时该根的{price}与确认日之后第 {horizon} 根{unit}线的末值计算涨跌幅。"
        "只统计观察期完整的样本，趋势线从确认该根起检验失效。"
        "区间会重叠，交叉与背离也来自同一组价格。没有模拟成交和费用，不能视为策略收益。"
    )
    return {"horizon": horizon, "cutoff": cutoff, "note": note, "rows": rows}
