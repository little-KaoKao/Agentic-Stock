"""Offline lessons built on the chart's own confirmed signals and forward windows."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from decimal import Decimal
from itertools import pairwise
from statistics import median

from . import quotes, technical
from .base import SAMPLE, digest, iso, today
from .ta.levels import BASIS, projected
from .ta.series import integer
from .ta.study import LABELS, _observation, _signals

VERSION = "teaching-1.0"
LINE_KEYS = ("support", "resistance")
NAMES = {
    "support": LABELS["support"],
    "resistance": LABELS["resistance"],
    **LABELS,
    "rsi_bull_divergence": "低点与 RSI 底背离候选",
    "rsi_bear_divergence": "高点与 RSI 顶背离候选",
}


def _side(key):
    if key in LINE_KEYS:
        return key
    if "divergence" in key:
        return "support" if "bull" in key else "resistance"
    return None


def _rule(key, result, horizon):
    side = _side(key)
    low = side == "support"
    radius = result["params"]["radius"]
    field = result["price_label"] if result["kind"] == "nav" else BASIS[result["params"]["basis"]]
    if key in LINE_KEYS:
        direction, verb = ("低于", "跌破") if low else ("高于", "突破")
        return (
            f"以{field}选取严格{direction}左右各 {radius} 根的两个相邻拐点。"
            f"第二点确认后锁定直线，按等距线性延伸，随后 {horizon} 根中"
            f"首次{result['price_label']}严格{verb}才记为后续失效。相等不算。"
        )
    if side:
        name = "RSI 14" if key.startswith("rsi") else "MACD 的 DIF"
        first, second = ("低点降低", "上升") if low else ("高点抬升", "下降")
        return (
            f"按{field}选相邻已确认价格拐点，{first}而对应的{name}{second}。"
            f"等右侧 {radius} 根收齐才成立。比较的是这两根的指标读数，不另挑指标拐点。"
        )
    a, b = ("EMA 13", "EMA 21") if key.startswith("ema") else ("DIF", "DEA")
    prior, present = ("不高于", "高于") if key.endswith("up") else ("不低于", "低于")
    return f"上一根 {a} {prior} {b}，本根 {a} 严格{present} {b}。等本根结束后才确认。"


def _observations(result, horizon, start, keys):
    """Use exactly the chart's signal detection, confirmation dates and price changes."""
    bars = result["bars"]
    dates = [b["date"] for b in bars]
    known = []
    for row in bars:
        known.append(max(known[-1] if known else "", row["available_date"]))
    groups = {key: [] for key in keys}
    excluded = {key: 0 for key in keys}
    pairs = {}
    for side, category in (("support", "low"), ("resistance", "high")):
        pairs[side] = {b["confirmed_i"]: (a, b) for a, b in pairwise(result["pivots"][category])}

    def stream():
        yield from _signals(result, result["asof"], known)
        rsi = result["indicators"]["rsi"]
        for side, adjacent in pairs.items():
            low = side == "support"
            key = "rsi_bull_divergence" if low else "rsi_bear_divergence"
            if key not in keys:
                continue
            for i, (a, b) in adjacent.items():
                first, second = rsi[a["i"]], rsi[b["i"]]
                if first is None or second is None:
                    continue
                if (
                    b["price"] < a["price"] and second > first
                    if low
                    else b["price"] > a["price"] and second < first
                ):
                    reason = (
                        f"{a['date']} 与 {b['date']} 的拐点价格由 {a['price']:.6g} "
                        f"变为 {b['price']:.6g}，RSI 14 由 {first:.3f} 变为 {second:.3f}，方向相反。"
                    )
                    yield key, i, reason, None

    for key, i, reason, anchors in stream():
        if key not in keys or (start and known[i] < start):
            continue
        # A historical release arriving out of order can expose several older signals
        # at once. Only the newest visible bar can be replayed as a new observation.
        if known[i] > bars[i]["available_date"] or (i + 1 < len(known) and known[i + 1] == known[i]):
            excluded[key] += 1
            continue
        event = _observation(key, i, reason, anchors, bars, dates, known, horizon)
        event.setdefault("invalid_date", None)
        event["observed"] = min(horizon, len(dates) - bisect_right(dates, known[i]))
        event["end_available"] = (
            known[bisect_left(dates, event["end_date"])] if event["end_date"] else None
        )
        event["immediate"] = bool(event["invalid_date"] == event["date"])
        event["i"] = i
        event["key"] = key
        side = _side(key)
        event["anchors"] = pairs[side][i] if side else ()
        groups[key].append(event)
    return groups, excluded, dates, known


def _replay(result, event, symbol, revision):
    key = event["key"]
    side = _side(key)
    view = {
        "layer": "ema" if key.startswith("ema") else "bare",
        "oscillator": "rsi" if key.startswith("rsi") else "macd",
        "show_auto": bool(side),
        "show_zones": False,
        "window": 60,
    }
    if side:
        view["side"] = side
        view["window"] = min(360, max(60, event["i"] - event["anchors"][0]["i"] + 12))
    # This payload is intentionally independent of all prices after confirmation.
    return {
        "symbol": symbol,
        "revision": revision,
        "period": result["period"],
        "asof": event["confirmed"],
        "freeze": event["confirmed"],
        "radius": result["params"]["radius"],
        "basis": result["params"]["basis"],
        "view": view,
    }


def _track(event, bars, dates, known):
    """Preserve the original slope; later bars can invalidate it but never replace it."""
    start = event["i"]
    last = bisect_left(dates, event["end_date"]) if event["end_date"] else len(dates) - 1
    trace = []
    support = event["key"] == "support"
    for j in range(start, last + 1):
        bar = bars[j]
        level = projected(event["anchors"], j)
        close = Decimal(str(bar["close"]))
        wick = bar["low"] if support else bar["high"]
        first = event["invalid_date"] == dates[j]
        if first:
            result = "首次失效"
        elif event["invalid_date"] and event["invalid_date"] < dates[j]:
            result = "失效后仅观察"
        elif close == level:
            result = "恰好相等"
        elif wick is not None and (
            (support and Decimal(str(wick)) < level) or (not support and Decimal(str(wick)) > level)
        ):
            result = "盘中越线后收回"
        else:
            result = "未失效"
        trace.append(
            {
                "date": dates[j],
                "available_date": known[j],
                "close": bar["close"],
                "value": float(level),
                "extreme": wick,
                "result": result,
            }
        )
    return trace


def _case(event, result, dates, known, symbol, revision):
    i, key = event["i"], event["key"]
    bars = result["bars"]
    case = {k: v for k, v in event.items() if k not in ("i", "anchors")}
    case.update(
        label=NAMES[key],
        freeze=event["confirmed"],
        side=_side(key),
        anchors=[],
        invalid=None,
        line_value=None,
        evidence=[],
        replay=_replay(result, event, symbol, revision),
    )
    metric = "rsi" if key.startswith("rsi") else "dif"
    for point in event["anchors"]:
        anchor = {k: point[k] for k in ("date", "price", "confirmed", "basis_date")}
        if "divergence" in key:
            anchor["metric"] = metric
            anchor["value"] = result["indicators"][metric][point["i"]]
        case["anchors"].append(anchor)
    if key in LINE_KEYS:
        a, b = event["anchors"]
        case["line_value"] = float(projected([a, b], i))
        case["slope"] = float(projected([a, b], a["i"] + 1) - projected([a, b], a["i"]))
        case["trace"] = _track(event, bars, dates, known)
        case["reason"] += (
            f"确认时{result['price_label']} {event['close']:.6g}，线值 {case['line_value']:.6g}。"
        )
        if event["invalid_date"]:
            index = bisect_left(dates, event["invalid_date"])
            case["invalid"] = {
                "date": dates[index],
                "available_date": known[index],
                "close": bars[index]["close"],
                "value": float(projected([a, b], index)),
            }
        if event["immediate"]:
            status = "确认当根已失效"
        elif event["invalid_date"]:
            status = "观察期内失效"
        else:
            status = "观察期内未失效" if event["end_date"] else "观察中"
    else:
        status = "观察完成" if event["end_date"] else "观察中"
        if not event["anchors"]:
            x, y = ("ema13", "ema21") if key.startswith("ema") else ("dif", "dea")
            for index in (i - 1, i):
                case["evidence"].append(
                    {
                        "date": dates[index],
                        x: result["indicators"][x][index],
                        y: result["indicators"][y][index],
                    }
                )
    if not event["end_date"] and status != "观察中":
        status += " · 窗口未满"
    case["status"] = status
    return case


def _nonoverlap(samples):
    """Earliest-first sensitivity check. This removes overlap, not dependence."""
    selected = []
    last = ""
    for event in samples:
        if event["confirmed"] > last:
            selected.append(event)
            last = event["end_available"]
    return {
        "count": len(selected),
        "rising": sum(e["change_pct"] > 0 for e in selected),
        "median_pct": median(e["change_pct"] for e in selected) if selected else None,
        "failed": sum(bool(e["invalid_date"]) for e in selected)
        if selected and selected[0]["key"] in LINE_KEYS
        else None,
    }


def _summarize(key, samples, excluded, result, dates, known, symbol, revision, horizon, limit):
    complete = [e for e in samples if e["end_date"]]
    changes = [e["change_pct"] for e in complete]
    valid = [e for e in complete if not e["immediate"]]
    line = key in LINE_KEYS
    total = len(complete)
    invalidated = sum(bool(e["invalid_date"]) for e in complete) if line else None
    immediate = total - len(valid) if line else None
    failed = invalidated - immediate if line else None
    rate = round(100 * failed / len(valid), 4) if line and valid else None
    midpoint = median(changes) if changes else None
    if not samples:
        conclusion = "所选区间没有已确认且能按原日复现的案例。"
    elif not total:
        conclusion = f"已确认 {len(samples)} 次，均未走满 {horizon} 根，暂不统计。"
    elif line:
        conclusion = f"完整观察 {total} 条，确认当根已有 {immediate} 条失效。"
        conclusion += (
            f"其余 {len(valid)} 条中，{failed} 条在随后 {horizon} 根内失效（{rate:.1f}%）。"
            if valid
            else "没有确认时仍然有效的完整样本。"
        )
    else:
        conclusion = (
            f"完整观察 {total} 次，随后 {horizon} 根中有 {sum(d > 0 for d in changes)} 次末值更高，"
            f"涨跌幅中位数 {midpoint:+.2f}%。"
        )
    return {
        "key": key,
        "label": NAMES[key],
        "rule": _rule(key, result, horizon),
        "count": len(samples),
        "complete": total,
        "pending": len(samples) - total,
        "excluded": excluded,
        "rising": sum(v > 0 for v in changes),
        "falling": sum(v < 0 for v in changes),
        "flat": sum(v == 0 for v in changes),
        "median_pct": midpoint,
        "invalidated": invalidated,
        "immediate": immediate,
        "eligible": len(valid),
        "failed": failed,
        "failure_pct": rate,
        "nonoverlap": _nonoverlap(valid),
        "conclusion": conclusion,
        "cases": [_case(e, result, dates, known, symbol, revision) for e in reversed(samples[-limit:])],
    }


def examples(
    symbol=SAMPLE,
    asof=None,
    period="day",
    revision=None,
    *,
    horizon=5,
    limit=3,
    radius=2,
    basis="wick",
    start=None,
    key=None,
):
    """Return historical evidence, with separate frozen requests for replaying each case."""
    horizon = integer(horizon, "观察根数", 1, 60)
    limit = integer(limit, "每类案例数", 1, 20)
    if start is not None:
        iso(start, "统计起日")
    if key is not None and key not in tuple(NAMES):
        raise ValueError("未知案例类型，可用 " + "、".join(NAMES))
    if revision is not None:
        revision = integer(revision, "行情版本", 1, 2**53 - 1)
    if not isinstance(symbol, str) or not symbol.strip():
        raise ValueError("请选择本地标的。")
    meta, bars, rev = quotes.load(symbol, revision)
    current = today()
    if asof is None:
        asof = max(
            (
                b.get("available_date") or b["date"]
                for b in bars
                if (b.get("available_date") or b["date"]) <= current
            ),
            default=current,
        )
    if iso(asof, "截止日") > current:
        raise ValueError("截止日不能晚于今天。")
    if start and start > asof:
        raise ValueError("统计起日不能晚于截止日。")
    labels = {"price_only": True, "price_label": "全收益点位"} if meta["kind"] == "TRI" else {}
    result = technical.analyze(bars, asof, period, radius=radius, basis=basis, **labels)
    keys = (key,) if key else tuple(NAMES)
    groups, excluded, dates, known = _observations(result, horizon, start, keys)
    rows = [
        _summarize(k, groups[k], excluded[k], result, dates, known, meta["id"], rev, horizon, limit)
        for k in keys
    ]
    warnings = list(result["warnings"])
    if any(excluded.values()):
        warnings.append("同日集中补报或发布时间错序，已排除确认日不能作为最新一根单独复现的候选。")
    if meta["adjustment"] in ("raw", "nav"):
        warnings.append("未对分红、份额折算等事件单独校正，这些变化可能影响信号和价格变化。")
    note = (
        f"历史事后重建。按确认当根的{result['price_label']}与确认日后第 {horizon} 根末值计算变化。"
        "完整样本才进入统计。线的后续失效率另剔除确认时已失效的候选。"
        "区间可能重叠，案例来自同一段历史，不能推断长期胜率。按原序列口径，未另计成交、分红或费用。"
    )
    instrument = {
        k: meta[k]
        for k in (
            "id",
            "code",
            "name",
            "kind",
            "market",
            "provider",
            "unit",
            "basis",
            "currency",
            "share",
            "disclosure",
            "adjustment",
        )
        if k in meta
    }
    instrument["data_version"] = digest(result["bars"])
    return {
        "version": VERSION,
        "technical_version": technical.VERSION,
        "symbol": meta["id"],
        "instrument": instrument,
        "revision": rev,
        "period": period,
        "start": start,
        "asof": asof,
        "actual": result["actual"],
        "visible": len(dates),
        "price_label": result["price_label"],
        "horizon": horizon,
        "params": {
            "radius": result["params"]["radius"],
            "basis": result["params"]["basis"],
            "horizon": horizon,
            "limit": limit,
            "start": start,
            "key": key,
        },
        "rows": rows,
        "warnings": warnings,
        "note": note,
    }
