"""Standalone print-friendly SVG for the annotated study. No CDN, CSS, scripts or fonts."""

from __future__ import annotations

from html import escape
from math import isfinite
from unicodedata import east_asian_width

from .levels import BASIS, SIDES
from .series import integer

INK, MUTED, RULE, PAPER = "#162f38", "#526b75", "#dbe5e7", "#ffffff"
RISE, FALL = "#bc3548", "#007962"
SUPPORT, RESISTANCE, HAND = "#145eb3", "#ac5209", "#743fc0"
SIDE_COLORS = {"support": SUPPORT, "resistance": RESISTANCE}
CURVES = ("#7444ac", "#b26a0c", "#008476", "#b43274")
OVERLAYS = {
    "bare": (),
    "boll": (("boll_mid", "中轨"), ("boll_upper", "上轨"), ("boll_lower", "下轨")),
    "ema": tuple((f"ema{x}", f"EMA {x}") for x in (8, 13, 21)),
    "long": tuple((f"ema{x}", f"EMA {x}") for x in (144, 169, 288, 338)),
}
OSCILLATORS = {
    "none": (),
    "macd": (("dif", "DIF"), ("dea", "DEA")),
    "kdj": (("k", "K"), ("d", "D"), ("j", "J")),
    "rsi": (("rsi", "RSI 14"),),
}
WIDTH, LEFT, RIGHT = 1200, 48, 1072
TOP, FLOOR = 176, 500


def _clean(value):
    return "".join(c for c in str(value) if c.isprintable() or c == "　")


def _cut(text, cells):
    acc = 0
    for i, c in enumerate(text):
        acc += 2 if east_asian_width(c) in ("W", "F") else 1
        if acc > cells:
            return text[:i] + "…"
    return text


def _num(value, places=4):
    if value is None:
        return "—"
    if abs(value) >= 1e8 or 0 < abs(value) < 10**-places:
        return f"{value:.4g}"
    raw = f"{value:.{places}f}"
    return raw[:-1] if raw.endswith("0") and places == 4 else raw


class _Canvas:
    def __init__(self):
        self.parts = []

    def label(self, x, y, text, size=14, color=INK, weight=400, anchor="start", cells=None):
        text = _clean(text)
        shown = _cut(text, cells) if cells else text
        more = f"<title>{escape(text)}</title>" if shown != text else ""
        self.parts.append(
            f'<text x="{x:.2f}" y="{y:.2f}" font-size="{size}" fill="{color}" '
            f'font-weight="{weight}" text-anchor="{anchor}">{escape(shown)}{more}</text>'
        )

    def rect(self, x, y, width, height, color, radius=0, stroke="none", opacity=1):
        self.parts.append(
            f'<rect x="{x:.2f}" y="{y:.2f}" width="{width:.2f}" height="{height:.2f}" '
            f'fill="{color}" rx="{radius}" stroke="{stroke}" opacity="{opacity}"/>'
        )

    def segment(self, x1, y1, x2, y2, color=RULE, width=1, dash=""):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.parts.append(
            f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" '
            f'stroke="{color}" stroke-width="{width}"{d}/>'
        )

    def dot(self, x, y, color, radius=4):
        self.parts.append(
            f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{radius}" stroke="white" '
            f'stroke-width="1.5" fill="{color}"/>'
        )

    def path(self, points, color, width=1.85):
        path = []
        move = True
        for x, v in points:
            if v is None:
                move = True
                continue
            path.append(f"{'M' if move else 'L'}{x:.2f},{v:.2f}")
            move = False
        if path:
            self.parts.append(
                f'<path d="{" ".join(path)}" fill="none" stroke="{color}" '
                f'stroke-width="{width}" stroke-linejoin="round" stroke-linecap="round"/>'
            )

    def finish(self, title, description, height):
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" role="img" width="{WIDTH}" height="{height}" '
            f'viewBox="0 0 {WIDTH} {height}" font-family="Microsoft YaHei UI, Microsoft YaHei, '
            'PingFang SC, Noto Sans CJK SC, sans-serif">'
            f"<title>{escape(_clean(title))}</title><desc>{escape(_clean(description))}</desc>"
            f'<rect width="100%" height="100%" fill="{PAPER}"/>' + "".join(self.parts) + "</svg>"
        )


def _drawings(drawings, rows, asof):
    mapping = {row["date"]: i for i, row in enumerate(rows)}
    for drawing in drawings or []:
        if not isinstance(drawing, dict) or drawing.get("type") not in ("line", "zone"):
            continue
        if "created_asof" in drawing and (
            not isinstance(drawing["created_asof"], str) or drawing["created_asof"] > asof
        ):
            continue
        points = drawing.get("points")
        if not isinstance(points, (list, tuple)) or len(points) != 2:
            continue
        try:
            pair = sorted((mapping[p["date"]], float(p["price"])) for p in points)
            if any(not isfinite(price) or not 0 < price <= 1e15 for _, price in pair):
                continue
            if pair[0][0] == pair[1][0] and drawing["type"] == "line":
                continue
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        yield drawing["type"], pair


def _header(c, result, title, source, adjustment, unit):
    period = "日线" if result["period"] == "day" else "已结束周线"
    rows = result["bars"]
    date_text = "截至 " + result["asof"] + "   /   末条 " + (result["actual"] or "—")
    c.rect(0, 0, WIDTH, 5, "#08776d")
    c.label(
        LEFT, 37, f"AGENTIC STOCK    /    读图练习    ·    {period}    ·    {date_text}", 14, MUTED, 600
    )
    c.label(LEFT, 79, title, 30, INK, 700, cells=47)
    c.label(
        LEFT,
        108,
        f"{source or '来源未注明'}    ·    {adjustment or '口径未注明'}    ·    单位 {unit}",
        14,
        MUTED,
        cells=110,
    )
    if rows:
        close = rows[-1]["close"]
        label = result["price_label"]
        c.label(1152, 41, f"{label}  /  {unit}", 14, MUTED, 500, "end", 24)
        c.label(1152, 79, _num(close), 30, INK, 700, "end")
        if len(rows) > 1:
            change = (close / rows[-2]["close"] - 1) * 100
            color = RISE if change > 0 else (FALL if change < 0 else MUTED)
            c.label(1152, 108, f"较上期 {change:+.2f}%", 16, color, 600, "end", 28)
    c.segment(LEFT, 126, 1152, 126)


def _legend(c, result, layer, auto, manual, zones):
    nav = result["kind"] == "nav"
    if nav:
        c.segment(LEFT, 149, LEFT + 26, 149, INK, 2)
        c.label(LEFT + 36, 154, result["price_label"], 14, INK, cells=10)
    else:
        c.rect(LEFT, 141, 11, 15, PAPER, stroke=RISE)
        c.label(68, 154, "涨", 14, RISE)
        c.rect(98, 141, 11, 15, FALL)
        c.label(118, 154, "跌", 14, FALL)
    if auto:
        visible = result.get("view", {}).get("side", "both")
        if visible != "resistance":
            c.segment(164, 149, 184, 149, SUPPORT, 3)
            c.label(193, 154, "支撑", 14, SUPPORT)
        if visible != "support":
            c.segment(249, 149, 269, 149, RESISTANCE, 3)
            c.label(278, 154, "压力", 14, RESISTANCE)
        c.segment(334, 149, 362, 149, MUTED, 2, "5 4")
        c.label(370, 154, "延伸" + (" / 阴影为区域" if zones else ""), 14, MUTED)
    if manual:
        c.segment(518, 149, 542, 149, HAND, 3)
        c.label(550, 154, "手绘", 14, HAND)
    if layer == "bare":
        label = "交易记录等距 · 线性坐标"
        if auto:
            label += (
                "    /    "
                + (result["price_label"] if nav else BASIS[result["params"]["basis"]])
                + "选点"
            )
            if result["freeze"]:
                label += "    /    冻结于 " + result["freeze"]
        c.label(1152, 154, label, 14, MUTED, 400, "end")
    else:
        for j, (key, name) in enumerate(OVERLAYS[layer]):
            x = 1152 - (len(OVERLAYS[layer]) - j - 1) * 137
            c.label(x, 154, f"{name} {_num(result['latest'][key])}", 13, CURVES[j], 600, "end", 18)


def _curves(c, curves, result, indices, x, y):
    for j, (key, _) in enumerate(curves):
        series = result["indicators"][key]
        c.path(((x(i), y(series[i]) if series[i] is not None else None) for i in indices), CURVES[j])


def _band(c, begin, end, y1, y2, color):
    if begin >= end:
        return
    top, bottom = sorted((y1, y2))
    c.rect(begin, top, end - begin, max(1.2, bottom - top), color, opacity=0.12)
    c.segment(begin, top, end, top, color, 1, "3 4")
    if bottom - top > 1:
        c.segment(begin, bottom, end, bottom, color, 1, "3 4")


def _annotate(c, line, x, y, last, color):
    a, b = line["anchors"]
    start, end = x(a["i"]), x(b["i"])
    y1, y2 = y(a["price"]), y(b["price"])
    c.segment(start, y1, end, y2, color, 2.7)
    c.segment(end, y2, x(last), y(line["value"]), color, 2.3, "7 4")
    for px, py in ((start, y1), (end, y2)):
        c.dot(px, py, color, 5)
    if line["invalid"]:
        event = line["invalid"]
        px, py = x(event["i"]), y(event["close"])
        for direction in (1, -1):
            c.segment(px - 5, py - 5 * direction, px + 5, py + 5 * direction, PAPER, 5.5)
            c.segment(px - 5, py - 5 * direction, px + 5, py + 5 * direction, color, 2.6)


def _prices(c, result, indices, x, slot, layer, auto, zones, manual):
    rows, nav = result["bars"], result["kind"] == "nav"
    low = min(rows[i]["close" if nav else "low"] for i in indices)
    high = max(rows[i]["close" if nav else "high"] for i in indices)
    for key, _ in OVERLAYS[layer]:
        series = result["indicators"][key]
        for i in indices:
            if series[i] is not None:
                low, high = min(low, series[i]), max(high, series[i])
    margin = max(0.09 * (high - low), high * 0.001)
    low, high = low - margin, high + margin

    def y(value):
        return TOP + (high - value) / (high - low) * (FLOOR - TOP)

    for i in range(6):
        value = low + (high - low) * i / 5
        c.segment(LEFT, y(value), RIGHT, y(value))
        c.label(RIGHT + 12, y(value) + 5, _num(value, 5 if high - low < 0.01 else 4), 13, MUTED)
    for i in sorted({round((len(indices) - 1) * j / 5) + indices.start for j in range(6)}):
        px = min(max(x(i), LEFT + 35), RIGHT - 35)
        c.label(px, FLOOR + 25, rows[i]["date"], 13, MUTED, 400, "middle")
    c.parts.append(
        f'<defs><clipPath id="price-view"><rect x="{LEFT}" y="{TOP}" '
        f'width="{RIGHT - LEFT}" height="{FLOOR - TOP}"/></clipPath></defs>'
        '<g clip-path="url(#price-view)">'
    )
    if auto and zones:
        for z in result["zones"]:
            _band(c, x(z["anchors"][0]["i"]), RIGHT, y(z["low"]), y(z["high"]), SIDE_COLORS[z["side"]])
    for kind, ((i, a), (j, b)) in manual:
        if kind == "zone":
            _band(c, x(i), RIGHT, y(a), y(b), HAND)
    if nav:
        c.path(((x(i), y(rows[i]["close"])) for i in indices), INK, 2.2)
        c.dot(x(indices[-1]), y(rows[indices[-1]]["close"]), INK)
    else:
        body = min(22, max(0.7, slot * 0.63))
        for i in indices:
            row, px = rows[i], x(i)
            op, close = row["open"], row["close"]
            color = RISE if close > op else (FALL if close < op else MUTED)
            c.segment(px, y(row["high"]), px, y(row["low"]), color, 1.25)
            c.rect(
                px - body / 2,
                min(y(op), y(close)),
                body,
                max(1, abs(y(op) - y(close))),
                PAPER if close > op else color,
                stroke=color,
            )
    _curves(c, OVERLAYS[layer], result, indices, x, y)
    if auto:
        for side, line in result["lines"].items():
            if line and result.get("view", {}).get("side", "both") in ("both", side):
                _annotate(c, line, x, y, len(rows) - 1, SIDE_COLORS[side])
    for kind, ((i, a), (j, b)) in manual:
        if kind == "line":
            c.segment(x(i), y(a), x(j), y(b), HAND, 2.6)
            if j < indices[-1]:
                projected = b + (b - a) * (indices[-1] - j) / (j - i)
                c.segment(x(j), y(b), x(indices[-1]), y(projected), HAND, 2.2, "6 5")
        c.dot(x(i), y(a), HAND, 4.2)
        c.dot(x(j), y(b), HAND, 4.2)
    c.parts.append("</g>")


def _panel(c, result, indices, x, slot, layer):
    if layer == "none":
        return 550
    top, bottom = 580, 676
    curves = OSCILLATORS[layer]
    series = result["indicators"]
    names = {"macd": "MACD    12 / 26 / 9", "kdj": "KDJ    9 / 3 / 3", "rsi": "RSI    14"}
    description = {"macd": "柱高 = 2 × (DIF − DEA)", "kdj": "J = 3K − 2D", "rsi": "Wilder 平滑"}
    c.label(LEFT, 562, names[layer], 15, INK, 600)
    c.label(247, 562, description[layer], 14, MUTED)
    for j, (key, name) in enumerate(curves):
        c.label(
            1152 - (len(curves) - 1 - j) * 170,
            562,
            f"{name}  {_num(series[key][indices[-1]], 5)}",
            14,
            CURVES[j],
            600,
            "end",
        )
    keys = [key for key, _ in curves] + (["macd"] if layer == "macd" else [])
    values = [series[key][i] for i in indices for key in keys if series[key][i] is not None]
    c.rect(LEFT, top, RIGHT - LEFT, bottom - top, "#f5f8f9", 4)
    if not values:
        message = (
            f"仅有{result['price_label']}，无最高最低价"
            if layer == "kdj" and result["kind"] == "nav"
            else "当前区间样本不足或分母为零"
        )
        c.label((LEFT + RIGHT) / 2, (top + bottom) / 2 + 5, message, 15, MUTED, 400, "middle")
        return bottom + 22
    if layer == "macd":
        high = max(abs(min(values)), abs(max(values))) or 1
        low = -high
    else:
        low, high = min(0, min(values)), max(100, max(values))

    def y(value):
        return top + (high - value) / (high - low) * (bottom - top)

    for val in (low, (low + high) / 2, high):
        c.label(RIGHT + 12, y(val) + 4, _num(val), 12, MUTED)
    c.segment(LEFT, y(0), RIGHT, y(0), "#bccfd2")
    if layer == "macd":
        for i in indices:
            bar = series["macd"][i]
            if bar is not None:
                c.segment(
                    x(i),
                    y(0),
                    x(i),
                    y(bar),
                    "#e59ba2" if bar >= 0 else "#75b7a8",
                    min(22, max(0.7, slot * 0.58)),
                )
    _curves(c, curves, result, indices, x, y)
    return bottom + 22


def _evidence(c, result, top, show_zones):
    price = result["price_label"]
    for j, (side, label) in enumerate(SIDES.items()):
        line, color = result["lines"][side], SIDE_COLORS[side]
        left = LEFT + 560 * j
        rows = 6 if show_zones else 5
        c.rect(left, top, 544, 32 + 24 * rows, "#f3f7fc" if not j else "#fcf7ef", 10)
        x = left + 18
        hidden = result.get("view", {}).get("side", "both") not in ("both", side)
        c.label(x, top + 27, f"候选{label}" + ("（未画入主图）" if hidden else ""), 17, color, 700)
        if not line:
            c.label(x, top + 64, "已确认的同类拐点不足两个，暂时留白。", 15, MUTED)
            continue
        verb = "跌破" if side == "support" else "突破"
        c.label(left + 526, top + 27, f"末条线值 {_num(line['value'])}", 15, color, 600, "end")
        for k, point in enumerate(line["anchors"]):
            c.label(
                x,
                top + 54 + k * 22,
                f"{k + 1}    {point['date']}    {_num(point['price'])}    /    {point['confirmed']} 确认",
                15,
                INK,
                cells=58,
            )
        if line["invalid"]:
            inv = line["invalid"]
            text = (
                f"×  {inv['date']} 首次{price}{verb}    {_num(inv['close'])}  "
                f"{'<' if not j else '>'}  {_num(inv['value'])}"
            )
        else:
            text = f"截至末条，尚未见{price}{verb}。"
        c.label(x, top + 103, text, 15, color, 600, cells=58)
        probe = line["first_probe"]
        note = (
            f"{probe['date']} 盘中{verb}后收回，不算失效。"
            if probe
            else f"两点间隔 {line['intervals']} 根，每根 {line['slope']:+.5g}。"
        )
        c.label(x, top + 128, note, 14, MUTED, cells=63)
        if show_zones:
            region = next((z for z in result["zones"] if z["side"] == side), None)
            text = "未找到相近的同类拐点"
            if region:
                text = f"{_num(region['low'])} 至 {_num(region['high'])}"
                if region["invalid"]:
                    text += f"   /   {region['invalid']['date']} 失效"
            c.label(x, top + 152, "水平区    " + text, 14, MUTED, cells=63)
    return top + 32 + 24 * (6 if show_zones else 5)


def render(
    result, title, source, adjustment, drawings, layer, unit, window, show_auto, show_zones, oscillator
):
    if layer not in tuple(OVERLAYS) or oscillator not in tuple(OSCILLATORS):
        raise ValueError("未知图层，请用 bare/boll/ema/long 及 macd/kdj/rsi/none")
    window = integer(window, "显示根数", 1, 2000)
    c = _Canvas()
    rows = result["bars"]
    _header(c, result, title, source, adjustment, unit)
    if not rows:
        c.label(LEFT, 188, "所选日期没有可用的完整记录，图表留白。", 19, MUTED)
        return c.finish(title, "没有可用的完整记录", 240)
    manual = list(_drawings(drawings, rows, result["asof"]))
    last = result.get("view", {}).get("viewport_end")
    stop = next((i + 1 for i, r in enumerate(rows) if r["date"] == last), len(rows))
    indices = range(max(0, stop - window), stop)
    slot = (RIGHT - LEFT) / len(indices)

    def x(i):
        return LEFT + (i - indices.start + 0.5) * slot

    _legend(c, result, layer, show_auto, bool(manual), show_zones)
    _prices(c, result, indices, x, slot, layer, show_auto, show_zones, manual)
    footer = _panel(c, result, indices, x, slot, oscillator)
    params = result["params"]
    if show_auto:
        footer = _evidence(c, result, footer, show_zones)
        basis = result["price_label"] if result["kind"] == "nav" else BASIS[params["basis"]]
        frozen = f"冻结于 {result['freeze']}    ·    " if result["freeze"] else ""
        line = (
            f"{frozen}{basis}严格高于或低于左右各 {params['radius']} 根才确认。"
            f"从第二点确认起，{result['price_label']}严格越过延长线才失效。"
        )
        c.label(LEFT, footer + 31, line, 14, INK, cells=145)
        footer += 31
    elif manual:
        c.label(LEFT, footer + 20, "手绘实线连接选点，虚线按同一斜率延伸。", 14, INK)
        footer += 20
    rules = f"末 {len(indices)} 根 / 共 {len(rows)} 根    ·    等距线性坐标    ·    超出视窗的标注会裁切"
    if stop < len(rows):
        rules = f"视窗 {rows[indices[0]]['date']} 至 {rows[indices[-1]]['date']}    ·    读图依据截至 {result['asof']}    ·    等距线性坐标"
    if layer == "boll":
        rules += f"    ·    布林 {params['boll_n']} / {params['boll_k']:g} 倍总体标准差"
    c.label(LEFT, footer + 26, rules, 13, MUTED, cells=122)
    c.label(1152, footer + 26, "历史练习    /    不构成投资建议", 13, MUTED, 500, "end")
    description = result["summary"] if show_auto else f"截至 {result['asof']}，未展示示范答案。"
    return c.finish(title, description, footer + 52)
