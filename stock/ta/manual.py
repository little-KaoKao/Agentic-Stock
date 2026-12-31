"""Account for hand-drawn lines at their recorded observation date, independently of automatic picks."""

from __future__ import annotations

from decimal import Decimal

from .levels import BASIS, SIDES, _test, collect, projected


def _evidence(points, rows, pivots, basis, created):
    out = []
    for p in points:
        bar = rows[p["i"]]
        observed = [
            label
            for key, label in (("open", "开"), ("high", "高"), ("low", "低"), ("close", "收"))
            if bar.get(key) == p["price"]
        ]
        if bar["open"] is None and observed:
            observed = ["点位或净值"]
        matches = []
        if created:
            for kind, label in (("low", "低点"), ("high", "高点")):
                pivot = pivots.get((p["date"], kind))
                if pivot and pivot["price"] == p["price"] and pivot["confirmed"] <= created:
                    matches.append(
                        {
                            "kind": kind,
                            "label": label,
                            "confirmed": pivot["confirmed"],
                            "basis": basis,
                            "basis_date": pivot["basis_date"],
                        }
                    )
        out.append(
            {**p, "observed": observed, "confirmed": matches, "label": "、".join(observed) or "自定价格"}
        )
    return out


def _case(rows, side, prices, at, created, label):
    low = side == "support"
    name = SIDES[side]
    edge = "低于" if low else "高于"
    check = prices[len(rows) - 1]
    invalid = probe = initial = None
    periods = None
    if at is None:
        sentence = "没有可核实的作画时点，只计算几何位置。"
    elif prices[at] <= 0:
        sentence = "作画时外推边界已不为正，不作价格检验。"
    else:
        stop = next((i for i in range(at, len(rows)) if prices[i] <= 0), len(rows))
        periods = stop - 1 - at
        initial = float(prices[at])
        invalid, probe = _test(rows[:stop], at, side, prices.__getitem__, label, created)
        if invalid and invalid["i"] == at:
            invalid["reason"] = f"作画时{label}已经{edge}{name}边界"
            sentence = invalid["reason"] + "，不能作为此后首次越界。"
        elif invalid:
            sentence = f"{invalid['date']} 首次{label}越界，{invalid['close']:g} {edge} {invalid['value']:.6g}。"
        elif stop < len(rows):
            sentence = f"{rows[stop]['date']} 起外推边界不为正。此前未越界，此后停止检验。"
        elif not periods:
            sentence = f"作画时{label}未越界，尚无后续记录。"
        else:
            sentence = f"作画后已观察 {periods} 根，暂未出现{label}越界。"
    return {
        "side": side,
        "value": float(check) if check > 0 else None,
        "at_creation": initial,
        "rule": f"{label}严格{edge}{name}边界才算越界，等于边界不算。",
        "invalid": invalid,
        "first_probe": probe,
        "periods": periods,
        "summary": sentence,
    }


def inspect(result, drawings):
    rows = result["bars"]
    if not rows or not drawings:
        return []
    index = {b["date"]: i for i, b in enumerate(rows)}
    basis = result["params"]["basis"]
    radius = result["params"]["radius"]
    pivots = {(p["date"], k): p for k, series in collect(rows, radius, basis).items() for p in series}
    label = result["price_label"]
    reviews = []
    for number, d in enumerate(drawings, 1):
        if (d.get("created_asof") or "") > result["asof"] or any(
            p["date"] not in index for p in d["points"]
        ):
            continue
        points = [{**p, "i": index[p["date"]]} for p in d["points"]]
        a, b = points
        created = d.get("created_asof")
        at = None
        reason = "缺少作画观察日。" if not created else ""
        if created:
            end = max((i for i, x in enumerate(rows) if x["date"] <= created), default=-1)
            # Do not retrospectively insert late data, since that could move the two points.
            if end < b["i"] or any(r["available_date"] > created for r in rows[: end + 1]):
                reason = "存在事后补入的记录，无法确认作画时的时间间距。"
            else:
                at = end
        anchors = _evidence(points, rows, pivots, basis, created if at is not None else None)
        change = None
        gap = b["i"] - a["i"]
        if d["type"] == "line":
            first, last = (Decimal(str(p["price"])) for p in points)
            change = float((last - first) / gap)
            levels = {
                i: projected(points, i)
                for i in range(at if at is not None else len(rows) - 1, len(rows))
            }
            boundaries = {"support": levels, "resistance": levels}
            if levels[len(rows) - 1] <= 0:
                reason += "外推价已不为正，这条线在当前位置没有价格参考意义。"
            formula = f"两点相隔 {gap} 根，每根变化 {change:+.7g}。从第二点按同一斜率延伸。"
        else:
            lo, hi = sorted(Decimal(str(p["price"])) for p in points)
            boundaries = {
                side: {i: q for i in range(at if at is not None else len(rows) - 1, len(rows))}
                for side, q in (("support", lo), ("resistance", hi))
            }
            formula = f"下沿 {float(lo):g}，上沿 {float(hi):g}。按支撑看下沿，按压力看上沿。"
        reviews.append(
            {
                "version": "manual-1",
                "number": number,
                "type": d["type"],
                "created_asof": created,
                "checked_to": result["actual"],
                "anchors": anchors,
                "intervals": gap,
                "slope": change,
                "geometry": formula,
                "warning": reason,
                "basis": basis,
                "basis_label": label if result["kind"] == "nav" else BASIS[basis],
                "radius": radius,
                "tests": {
                    side: _case(rows, side, values, at, created, label)
                    for side, values in boundaries.items()
                },
            }
        )
    return reviews
