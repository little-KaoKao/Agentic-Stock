"""Price evidence: strict extrema, immutable trend anchors and horizontal zones."""

from __future__ import annotations

from decimal import Decimal

BASIS = {"wick": "影线极值", "body": "实体边缘", "close": "收盘"}
SIDES = {"support": "支撑", "resistance": "压力"}


def _field(row, direction, basis):
    if basis == "close":
        return row["close"]
    if basis == "body":
        choose = min if direction == "low" else max
        return choose(row["open"], row["close"])
    return row[direction]


def collect(rows, radius, basis):
    """Choose extrema only once the entire right-hand window is visible."""
    result = {"low": [], "high": []}
    known = ""
    known_dates = []
    for row in rows:
        known = max(known, row["available_date"])
        known_dates.append(known)
    for key, func in (("low", min), ("high", max)):
        values = [_field(b, key, basis) for b in rows]
        for i in range(radius, len(rows) - radius):
            neighbours = values[i - radius : i] + values[i + 1 : i + radius + 1]
            extreme = func(neighbours)
            qualifies = values[i] < extreme if key == "low" else values[i] > extreme
            if not qualifies:
                continue
            at = i + radius
            stamp = rows[i]["date"]
            basis_date = stamp
            if basis == "wick":
                basis_date = rows[i].get(key + "_date", stamp)
            elif basis == "body" and values[i] == rows[i]["open"]:
                basis_date = rows[i].get("week_start", stamp)
            result[key].append(
                {
                    "date": stamp,
                    "price": values[i],
                    "i": i,
                    "confirmed": known_dates[at],
                    "confirmed_i": at,
                    "basis_date": basis_date,
                }
            )
    return result


def projected(anchors, i):
    a, b = anchors
    start, end = (Decimal(str(p["price"])) for p in (a, b))
    return start + (end - start) * (i - a["i"]) / (b["i"] - a["i"])


def _test(rows, start, side, price_at, label, known):
    """First close outside the boundary wins. Touching it does not invalidate."""
    below = side == "support"
    cross = "跌破" if below else "突破"
    first_probe = None
    for i in range(start, len(rows)):
        row = rows[i]
        known = max(known, row["available_date"])
        level = price_at(i)
        close = Decimal(str(row["close"]))
        crossed = close < level if below else close > level
        if crossed:
            return {
                "date": row["date"],
                "i": i,
                "close": row["close"],
                "available_date": known,
                "value": float(level),
                "reason": f"首次{label}{cross}{SIDES[side]}边界",
            }, first_probe
        extreme = row["low" if below else "high"]
        if extreme is not None and first_probe is None:
            touched = Decimal(str(extreme)) < level if below else Decimal(str(extreme)) > level
            if touched:
                first_probe = {
                    "date": row["date"],
                    "i": i,
                    "price": extreme,
                    "close": row["close"],
                    "value": float(level),
                }
    return None, first_probe


def trend(rows, points, side, radius, basis, label):
    if len(points) < 2:
        return None
    anchors = points[-2:]
    a, b = anchors
    gap = b["i"] - a["i"]
    slope = (Decimal(str(b["price"])) - Decimal(str(a["price"]))) / gap
    invalid, probe = _test(
        rows, b["confirmed_i"], side, lambda i: projected(anchors, i), label, b["confirmed"]
    )
    extremum = "低" if side == "support" else "高"
    direction = "低于" if side == "support" else "高于"
    nav = rows[0]["open"] is None
    base = label if nav else BASIS[basis]
    rule = (
        f"从第二点确认起，{label}严格{direction}延长线才算失效，恰好相等不算。"
        if nav
        else f"从第二点确认的这根起，收盘严格{direction}延长线才算失效。"
        "只在盘中越线后收回，或收盘恰好相等，均不算。"
    )
    return {
        "side": side,
        "anchors": anchors,
        "confirmed": b["confirmed"],
        "slope": float(slope),
        "intervals": gap,
        "basis": basis,
        "value": float(projected(anchors, len(rows) - 1)),
        "invalid": invalid,
        "first_probe": probe,
        "reason": (
            f"取{base}，找严格{direction}左右各 {radius} 根的{extremum}点。"
            f"连接最近两个已确认点，间隔 {gap} 根，每根变化 {float(slope):+.6g}。"
        ),
        "rule": rule,
    }


def zone(rows, points, side, count, tolerance, label):
    """The latest pair within tolerance over the last 120 bars, not fitted to outcomes."""
    recent = [p for p in points if p["i"] >= count - 120]
    for i in range(len(recent) - 1, 0, -1):
        b = recent[i]
        for a in reversed(recent[:i]):
            low, high = sorted((a["price"], b["price"]))
            if high > low * (1 + tolerance / 100) + 1e-13:
                continue
            edge = Decimal(str(low if side == "support" else high))
            invalid, probe = _test(
                rows, b["confirmed_i"], side, lambda _, value=edge: value, label, b["confirmed"]
            )
            return {
                "side": side,
                "low": low,
                "high": high,
                "anchors": [a, b],
                "confirmed": b["confirmed"],
                "invalid": invalid,
                "first_probe": probe,
                "reason": f"近 120 根中最近一对同类拐点，价差不超过较低价的 {tolerance:g}%。",
                "rule": f"从第二点确认起，{label}跌破区间下沿失效。"
                if side == "support"
                else f"从第二点确认起，{label}突破区间上沿失效。",
            }
    return None
