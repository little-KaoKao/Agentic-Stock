"""One deterministic, offline entry point for chart research and replay."""

from __future__ import annotations

from .ta.indicators import calculate
from .ta.levels import BASIS, collect, trend, zone
from .ta.series import day, integer, number, visible
from .ta.study import summarize as study
from .ta.teaching import explanations

VERSION = "technical-1.2"
__all__ = ["VERSION", "analyze", "study", "svg"]


def svg(
    result,
    title="投研图",
    source="",
    adjustment="",
    drawings=None,
    *,
    layer="bare",
    unit="元",
    window=90,
    show_auto=True,
    show_zones=False,
    oscillator="macd",
):
    """Render the existing analysis without querying or calculating future observations."""
    from .ta.render import render

    return render(
        result,
        title,
        source,
        adjustment,
        drawings,
        layer,
        unit,
        window,
        show_auto,
        show_zones,
        oscillator,
    )


def analyze(
    bars,
    asof,
    period="day",
    freeze=None,
    *,
    boll_n=21,
    boll_k=1.382,
    radius=2,
    basis="wick",
    zone_pct=1.5,
    price_only=False,
    price_label=None,
):
    """Use only available observations through asof, freeze anchor discovery independently.

    Input dates are ISO local YYYY-MM-DD. Historical observations without available_date
    are treated as same-day reconstructions. No data access, clocks or mutations here.
    """
    day(asof, "截止日")
    if freeze is not None:
        freeze = min(day(freeze, "冻结日"), asof)
    if period not in ("day", "week"):
        raise ValueError("周期只能为 day 或 week")
    if basis not in tuple(BASIS):
        raise ValueError("选点方式只能为 wick、body 或 close")
    if not isinstance(price_only, bool):
        raise ValueError("price_only 应为布尔值")  # noqa: TRY004 - unified public validation error
    if price_label is not None and (
        not isinstance(price_label, str) or not 1 <= len(price_label) <= 12 or not price_label.isalnum()
    ):
        raise ValueError("点位名称限 1 至 12 个汉字、字母或数字")
    boll_n = integer(boll_n, "布林窗口", 2, 500)
    boll_k = number(boll_k, "布林倍数", 0.01, 20)
    radius = integer(radius, "确认半径", 1, 30)
    zone_pct = number(zone_pct, "水平区容差百分比", 0, 30)
    excluded = []
    rows = visible(bars, asof, freeze, period, excluded)
    warnings = []
    if excluded:
        warnings.append(
            f"冻结回放已隔离 {len(excluded)} 条会改写历史的迟报。解除冻结可以查看重算后的完整记录。"
        )
    kind = ("nav" if rows[0]["high"] is None else "ohlc") if rows else None
    label = "收盘"
    if kind == "nav":
        basis = "close"
        label = (price_label or "点位") if price_only else "净值"
        warnings.append(f"仅有{label}，按{label}选点，无盘中价格和 KDJ。")
    if not rows:
        warnings.append("截至所选日期没有可用的完整数据，请核对日期与周期。")
    if period == "week":
        warnings.append("按自然周聚合已有交易记录，周五才纳入当周，未验证每周有无漏报。")
    elif rows and rows[-1]["date"] != asof:
        warnings.append(f"截止日缺少当日记录，末条为 {rows[-1]['date']}，可能休市或尚未更新。")
    if len(rows) < 338:
        warnings.append("样本未满相应窗口的指标留空，最长 EMA 需要 338 根。")
    if len(rows) < boll_n:
        warnings.append(f"布林带需 {boll_n} 根，当前仅 {len(rows)} 根。")
    count = len(rows)
    if freeze:
        count = next((i for i, row in enumerate(rows) if row["available_date"] > freeze), len(rows))
    pivots = collect(rows[:count], radius, basis)
    lines, zones = {}, []
    for side, key, name in (("support", "low", "低"), ("resistance", "high", "高")):
        points = pivots[key]
        lines[side] = trend(rows, points, side, radius, basis, label)
        if not lines[side]:
            warnings.append(f"已确认{name}点不足两个，无法连接趋势线。")
        region = zone(rows, points, side, count, zone_pct, label)
        if region:
            zones.append(region)
    series = calculate(rows, boll_n, boll_k)
    result = {
        "version": VERSION,
        "asof": asof,
        "period": period,
        "freeze": freeze,
        "actual": rows[-1]["date"] if rows else None,
        "kind": kind,
        "bars": rows,
        "excluded_late": excluded,
        "pivots": pivots,
        "lines": lines,
        "zones": zones,
        "price_only": price_only,
        "price_label": label,
        "indicators": series,
        "latest": {name: values[-1] if values else None for name, values in series.items()},
        "params": {
            "boll_n": boll_n,
            "boll_k": boll_k,
            "radius": radius,
            "basis": basis,
            "zone_pct": zone_pct,
        },
        "warnings": warnings,
    }
    if price_only:
        result["params"].update(price_only=True, price_label=price_label)
    result["summary"], result["lessons"] = explanations(result)
    result["study"] = study(result)
    return result
