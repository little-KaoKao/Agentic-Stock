"""Plain-language explanations generated solely from visible values."""


def _fmt(n):
    return "—" if n is None else f"{n:.5f}".rstrip("0").rstrip(".")


def _pair(values, first, second):
    return " / ".join(_fmt(values[k]) for k in (first, second))


def explanations(result):
    rows, params = result["bars"], result["params"]
    last = result["latest"]
    n, k = params["boll_n"], params["boll_k"]
    nav = result["kind"] == "nav"
    if not rows:
        return "截至所选日期没有可用的完整数据。", {
            key: "暂无数据，无法说明。"
            for key in ("candle", "trend", "ema", "boll", "macd", "kdj", "rsi")
        }
    row = rows[-1]
    close = row["close"]
    label = result["price_label"]
    if nav:
        candle = f"折线连接每个日期的{label}。末值 {_fmt(close)}，没有盘中高低和实体，不能推断盘中路径。"
    else:
        op = row["open"]
        candle = (
            f"开盘 {_fmt(op)} 到收盘 {_fmt(close)} 形成实体，"
            f"上端最高 {_fmt(row['high'])}，下端最低 {_fmt(row['low'])}。"
            "颜色看开收，和前一根收盘比可能方向不同。"
        )
    support = result["lines"]["support"]
    summary = f"{row['date']} {label} {_fmt(close)}。"
    if support:
        a, b = support["anchors"]
        inv = support["invalid"]
        summary += f"支撑延长线 {_fmt(support['value'])}，"
        summary += f"{inv['date']} 首次{label}跌破。" if inv else f"截至该日未见{label}跌破。"
        trend = (
            support["reason"] + f"第一点 {a['date']} 为 {_fmt(a['price'])}，于 {a['confirmed']} 确认。"
            f"第二点 {b['date']} 为 {_fmt(b['price'])}，于 {b['confirmed']} 确认。"
            + support["rule"]
            + "改变选点可能改变结论。"
        )
    else:
        summary += "已确认低点不足两个，暂不画支撑线。"
        trend = (
            f"找严格低于左右各 {params['radius']} 根的低点，等待右侧全部出现。"
            "只有一个拐点还不能确定斜率。换取样周期或选点会改变结果。"
        )
    messages = {
        "candle": candle,
        "trend": trend,
        "ema": (
            f"EMA 13 / 21 为 {_pair(last, 'ema13', 'ema21')}。短线对近期变化更敏感。"
            "144 与 169、288 与 338 各围成一条慢速隧道。震荡时可能连续反向穿越。"
        ),
        "boll": (
            f"比较{label} {_fmt(close)} 与中轨 {_fmt(last['boll_mid'])}。"
            f"中轨取最近 {n} 根均值，上下各 {k:g} 倍总体标准差，"
            f"上轨 / 下轨为 {_pair(last, 'boll_upper', 'boll_lower')}。贴轨可能持续，不能据此断言反转。"
        ),
        "macd": (
            f"DIF / DEA 为 {_pair(last, 'dif', 'dea')}。先算 EMA 12 减 EMA 26，再对差值取 EMA 9。"
            "柱高是两线差的两倍。DIF 由下往上穿 DEA 也可能只是短暂反弹。"
        ),
        "kdj": (
            "没有最高与最低价，无法计算 KDJ。"
            if nav
            else f"K / D 为 {_pair(last, 'k', 'd')}。看收盘在 9 根高低区间的位置，两次平滑后比较快慢，"
            "J = 3K − 2D。区间不变时位置无定义，高位也可能持续。"
        ),
        "rsi": (
            f"RSI 14 为 {_fmt(last['rsi'])}。比较最近涨幅和跌幅的平滑均值，"
            "100 × 平均上涨量 ÷ 两者之和。无波动时分母为零，读数偏高也不保证回落。"
        ),
    }
    return summary, messages
