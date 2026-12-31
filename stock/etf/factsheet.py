"""One ETF, one set of dated observations. No inferred trades, prices or filled gaps."""

from __future__ import annotations

from html import escape

TEAL = "#08796c"
INK = "#173945"
MUTED = "#57737a"
RISE = "#c4473a"
FALL = "#16815e"
BLUE = "#345fc8"
ORANGE = "#b86811"


def summary(result):
    from ..reports import fmt

    rows = result["history"]
    row = rows[-1]
    latest = next(r for r in reversed(rows) if r["current"] is not None)
    splits = [r["asset_bridge"] for r in rows if r["asset_bridge"]]
    opposite = sum(b["scale_change"] * b["share_effect"] < 0 for b in splits)
    coverage = {
        "sessions": len(rows),
        "reported": sum(r["current"] is not None for r in rows),
        "comparable": sum(r["delta"] is not None for r in rows),
        "turnover": sum(bool(r["turnover"]) for r in rows),
        "scale": len(splits),
        "opposite": opposite,
    }
    facts = []
    if row["current"] is None:
        facts.append(
            f"末个交易日 {row['date']} 未取得该产品份额。状态为{row['status']}。最后已见 {latest['date']} 的 {fmt(latest['current'])} 万份，未将旧值结转。"
        )
    elif row["delta"] is None:
        facts.append(
            f"{row['date']} 披露 {fmt(row['current'])} 万份，单日变化留空。状态为{row['status']}。"
        )
    else:
        pct = f"（{fmt(row['pct'], 4, True)}%）" if row["pct"] is not None else "（前值为零，增幅留空）"
        facts.append(
            f"{row['date']} 披露 {fmt(row['current'])} 万份，较 {row['previous_date']} 变化 {fmt(row['delta'], 2, True)} 万份{pct}。"
        )
    b = row["asset_bridge"]
    if b:
        facts.append(
            f"按两日单位净值估算，规模变化 {fmt(b['scale_change'], 2, True)} 万元，份额变化贡献 {fmt(b['share_effect'], 2, True)} 万元，净值变化贡献 {fmt(b['nav_effect'], 2, True)} 万元。"
        )
        if b["scale_change"] * b["share_effect"] < 0:
            facts.append("这一天份额与估算规模方向相反。净值变化对原有份额的影响超过了份额增减的影响。")
    elif row["current"] is not None:
        facts.append(
            "单日金额留空。" + row.get("estimate_note", "没有可同时核实的两日单位净值及可比身份。")
        )
    if row["turnover"]:
        trade = row["turnover"]
        facts.append(
            f"当天场内成交 {fmt(trade['volume'] / 10000)} 万份，成交额 {fmt(trade['amount'] / 10000)} 万元。同一份额可以反复转手。"
        )
    return {"coverage": coverage, "observations": facts, "last_session": row}


def graphic(result):
    from ..reports import fmt

    rows = result["history"][-60:]
    count = len(rows)
    left, right = 152, 1052
    step = (right - left) / max(1, count)
    title = f"{result['market']} {result['code']}　·　{rows[0]['date']} 至 {rows[-1]['date']}"
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1100 678" font-family="Microsoft YaHei, sans-serif" role="img">',
        "<title>"
        + escape(title)
        + '　份额、日差与单位净值</title><rect width="1100" height="678" fill="white"/>',
    ]

    def text(x, y, value, *, color=INK, size=15, anchor="start", bold=400):
        parts.append(
            f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{color}" text-anchor="{anchor}" font-weight="{bold}">{escape(str(value))}</text>'
        )

    def stroke(x1, y1, x2, y2, color="#dfe9ea", width=1, dash="none"):
        parts.append(
            f'<path d="M{x1:.2f},{y1:.2f} L{x2:.2f},{y2:.2f}" stroke="{color}" stroke-width="{width}" stroke-dasharray="{dash}" fill="none"/>'
        )

    def x(i):
        return left + (i + 0.5) * step

    text(36, 42, title, size=21, bold=700)
    text(right, 42, f"末段 {count} 个交易日 · 缺值不连线", anchor="end", color=MUTED)
    for i in sorted({round((count - 1) * n / 5) for n in range(6)}):
        stroke(x(i), 91, x(i), 597, "#e1eded", 1, "4 5")
        text(x(i), 625, rows[i]["date"], anchor="middle", size=14, color=MUTED)

    def panel(label, top, series, digits, *, bars=False):
        text(36, top, label, bold=700, size=17)
        low_y, high_y = top + 146, top + 29
        vals = [v for line, _, _ in series for v in line if v is not None]
        if not vals:
            text(left, top + 92, "本段无已核实的记录", color=MUTED)
            return
        lo, hi = min(vals), max(vals)
        if bars:
            hi = max(abs(lo), abs(hi), 0.01) * 1.08
            lo = -hi
        else:
            pad = max((hi - lo) * 0.08, abs(hi) * 0.0001, 10 ** (-digits))
            lo, hi = lo - pad, hi + pad

        def y(v):
            return low_y - (v - lo) / (hi - lo) * (low_y - high_y)

        for val in [hi, (hi + lo) / 2, lo]:
            stroke(left, y(val), right, y(val), "#8facb0" if bars and val == 0 else "#dfe9ea")
            text(
                left - 12,
                y(val) + 5,
                fmt(val, digits, bars and val != 0),
                anchor="end",
                color=MUTED,
                size=14,
            )
        for line, color, dash in series:
            for i, v in enumerate(line):
                if v is None:
                    continue
                if bars:
                    c = RISE if v > 0 else FALL if v < 0 else MUTED
                    w = min(34, step * 0.58)
                    parts.append(
                        f'<rect x="{x(i) - w / 2:.2f}" y="{min(y(0), y(v)):.2f}" width="{w:.2f}" height="{max(1, abs(y(v) - y(0))):.2f}" fill="{c}"/>'
                    )
                    continue
                if i and line[i - 1] is not None:
                    stroke(x(i - 1), y(line[i - 1]), x(i), y(v), color, 2.8, dash)
                parts.append(
                    f'<circle cx="{x(i):.2f}" cy="{y(v):.2f}" r="{3 if dash == "none" else 2}" fill="{color}"/>'
                )

    panel("流通份额 · 万份", 72, [([r["current"] for r in rows], TEAL, "none")], 2)
    panel("单日变化 · 万份", 259, [([r["delta"] for r in rows], TEAL, "none")], 2, bars=True)
    text(right, 259, "正值在上，负值在下", color=MUTED, anchor="end")
    text(707, 438, "━━　场内收盘", color=BLUE)
    text(898, 438, "┄┄　单位净值", color=ORANGE)
    panel(
        "价格与净值 · 元/份",
        438,
        [
            ([(r["turnover"] or {}).get("close") for r in rows], BLUE, "none"),
            ([r["nav"] for r in rows], ORANGE, "7 5"),
        ],
        4,
    )
    text(
        36,
        658,
        "净值仅列通过两日估算校验的产品日。成交量、份额日差与资产规模各有不同含义。",
        color=MUTED,
        size=14,
    )
    return "".join(parts) + "</svg>"


def render(result, stamp):
    from ..reports import Document, fmt

    r = result
    info = r
    counts = info["coverage"]
    rows = r["history"]
    last = rows[-1]
    current = next(row for row in reversed(rows) if row["current"] is not None)
    mapping = r["mapping"]
    doc = Document(f"{r['code']} {r['name']} · 单只 ETF 复核", stamp, graphic(r))
    doc.p(
        f"{r['market']}　{r['start']} 至 {r['end']}　·　{r['industry']}　·　{r['index']} {r.get('index_code') or '代码待核'}"
    )
    if r["retrospective"] or r["warnings"]:
        for msg in r["warnings"]:
            doc.p(msg, "aside")
    doc.p("".join(info["observations"]), "aside")
    if r.get("event"):
        event = r["event"]
        doc.p(f"{event['kind']}　{event['note']}　{event['source']}")
    doc.illustration()
    doc.p(
        f"区间含 {counts['sessions']} 个交易日。有份额 {counts['reported']} 日，可算日差 {counts['comparable']} 日，已核成交 {counts['turnover']} 日。"
    )
    if counts["scale"]:
        doc.p(
            f"有 {counts['scale']} 日可拆解估算规模，其中 {counts['opposite']} 日份额与规模一增一减。零变化未计入反向次数。频次只描述当前样本，不代表未来走势。"
        )
    b = last.get("asset_bridge")
    trade = last.get("turnover")
    if b:
        doc.p("份额增减和净值各影响了多少", "h2")
        doc.table(
            ["日期", "流通份额 · 万份", "单位净值 · 元/份", "估算规模 · 万元"],
            [
                [b["start"], fmt(last["previous"]), fmt(b["base_nav"], 4), fmt(b["scale_start"])],
                [b["end"], fmt(last["current"]), fmt(b["day_nav"], 4), fmt(b["scale_end"])],
            ],
        )
        doc.p(
            f"份额项用当日净值计价。{fmt(last['delta'], 2, True)} 万份 × {fmt(b['day_nav'], 4)} 元/份 = {fmt(b['share_effect'], 6, True)} 万元。"
        )
        doc.p(
            f"净值项用原有份额计量。{fmt(last['previous'])} 万份 ×（{fmt(b['day_nav'], 4)} − {fmt(b['base_nav'], 4)}）元/份 = {fmt(b['nav_effect'], 6, True)} 万元。"
        )
        doc.p(
            f"两项相加再计入 {fmt(b['residual'], 6)} 万元显示精度差，估算规模变化为 {fmt(b['scale_change'], 6, True)} 万元。"
        )
        doc.p(b["note"])
        if last.get("premium_pct") is not None:
            doc.p(
                f"收盘价 {fmt(trade['close'], 3)} 元，较单位净值的折溢价为 {fmt(last['premium_pct'], 3, True)}%。按收盘价除以当日单位净值再减一，未计交易费用，也无法用于盘中成交。"
            )
    else:
        for item in last.get("nav_conflicts", []):
            doc.p(
                f"{item['day']} 单位净值待核。日表 {item['daily']}，补样 {item['additional']} 元/份，已暂停估算。",
                "aside",
            )
    doc.p("逐日核对", "h2")
    doc.p(
        "最近日期在上。份额和成交量用万份，价格与单位净值用元/份，金额用万元。空位表示缺失或未通过相应条件。图示最多取末 60 个交易日，完整记录见同包 data.json。"
    )

    def trade_value(row, key):
        item = row["turnover"]
        return fmt(item[key] / 10000) if item else "—"

    doc.table(
        ["所属日", "份额", "单日变化", "成交量", "成交额", "净值", "估算申赎", "状态"],
        [
            [
                row["date"],
                fmt(row["current"]),
                fmt(row["delta"], 2, True),
                trade_value(row, "volume"),
                trade_value(row, "amount"),
                fmt(row["nav"], 4),
                fmt(row["estimated_amount"], 3, True),
                row["status"],
            ]
            for row in reversed(rows)
        ],
    )
    doc.p("所属日与原始记录", "h2")
    doc.p(
        f"最后一条实得记录为 {current['date']}。字段 {current['field']}，原单位为{current['raw_unit']}。{current['normalization']}。批次 {current['batch']}，版本 {current['version']}。"
    )
    doc.p(
        f"原件抓取 {current['fetched']}，首次观察 {current['first_seen']}，独立披露时间 {current.get('published') or '未知'}。"
    )
    doc.p(f"份额原件　{current['url']}　SHA256 {current['sha256']}")
    if mapping.get("source"):
        doc.p(f"跟踪关系　{mapping.get('effective', '日期待核')}　{mapping['source']}")
    if current["turnover"]:
        t = current["turnover"]
        doc.p(f"成交　{t['locator']}　{t['source']}　抓取 {t['fetched']}　SHA256 {t['sha256']}")
    if current.get("nav_identity"):
        doc.p(f"基金扩位简称更名公告　{current['nav_identity']['source']}")
    for item in current.get("nav_sources", []):
        doc.p(
            f"{item['day']}　{item.get('name', '天天基金场内单位净值日表')}　{item['source']}　抓取 {item['fetched']}　SHA256 {item['hash']}"
        )
    doc.p(
        "金额只采用连续两个交易日通过校验的境内 A 股可比产品。优先采用天天基金的场内单位净值日表。历史缺日时深市另查深交所净值表，沪市只在少量产品用天天基金单只曲线交叉核对。后补净值用于事后研究。"
    )
    doc.p(r["as_of_note"])
    doc.p(r["disclaimer"], "aside")
    cmd = f".\\stock.cmd etf detail {r['code']} --market {r['market']} --start {r['start']} --end {r['end']}"
    if r["retrospective"]:
        cmd += f" --mapping-day {r['mapping_day']}"
    doc.p(
        "复算使用当前数据库。若交易所修订或补采，结果可能变化。请保留此包，按记录的原件摘要核对当时值。"
    )
    return doc, cmd + " --brief --export"
