"""Single-source, inspectable monthly budgeting and drawdown experiments."""

from __future__ import annotations

from collections import defaultdict, deque
from datetime import date

from .ledger.common import CENT, ONE, ZERO, D, amount, integer, money, number, percent
from .ledger.model import Account, Session, sessions

VERSION = "monthly-drawdown/1.0"


def _explain(fixed, timing, curve, delta):
    gap_idx = min(range(len(curve)), key=lambda i: curve[i]["gap"])
    gap = curve[gap_idx]
    first = last = gap_idx
    while first and curve[first - 1]["gap"] < 0:
        first -= 1
    while last + 1 < len(curve) and curve[last + 1]["gap"] < 0:
        last += 1
    lag = gap["gap"] < 0
    worst = {
        "date": gap["date"],
        "amount": gap["gap"],
        "lagged": lag,
        "start": curve[first]["date"] if lag else None,
        "end": curve[last]["date"] if lag else None,
    }
    if lag:
        stage = (
            f"择时在 {worst['start']} 至 {worst['end']} 落后，"
            f"其中 {gap['date']} 少 {abs(gap['gap']):,.2f} 元。"
        )
    else:
        stage = "本段未观察到择时账户日末落后，持续上涨时持币仍可能拖累收益。"
    relation = f"{'多' if delta > 0 else '少'} {abs(delta):,.2f} 元" if delta else "与定投相同"
    dd_gap = round(timing["max_drawdown_pct"] - fixed["max_drawdown_pct"], 6)
    risk = (
        f"择时净值最大回撤{'增大' if dd_gap > 0 else '减小'} {abs(dd_gap):.2f} 个百分点。"
        if abs(dd_gap) >= 0.005
        else "按两位小数看，两者最大回撤接近。"
    )
    if delta > 0 and dd_gap > 0.005:
        risk += "本段多赚的同时承受了更深的账面回撤。"
    exposure = (
        f"平均仓位为定投 {fixed['avg_exposure_pct']:.1f}%、"
        f"择时 {timing['avg_exposure_pct']:.1f}%，现金比例也会影响差异。"
    )
    return worst, f"同额入金后，择时期末总资产{relation}。{risk}{stage}{exposure}"


def _notes(rows, mode, params, fixed, timing):
    budget, reserve, fee, threshold, window = (
        params[k] for k in ("budget", "reserve", "fee", "threshold", "window")
    )
    rules = [
        (
            f"每月首个样本日开盘或受理前各入金 {budget:g} 元。甲按计划全投，乙先投 "
            f"{100 - reserve:g}%，其余留作现金。现金不计息，不借款。"
        ),
        (
            f"从区间内此前 {window} 条收盘价或单位净值取最高值。当日较该高点回落至少 "
            f"{threshold:g}% 时，乙一次用完当时可用的预留金。回落幅度缩至 {threshold / 2:g}% "
            "或以下后重新允许触发。连续下跌期间不重复加仓。"
        ),
        (
            "信号在当日收盘或公布后形成，下一可受理样本日才执行。暂停申购或零成交量时顺延。"
            "信号不预支次月入金，期末待成交款保留为现金。预算不足时记录未成交。"
        ),
        (
            f"预算包含费用。净买入额按预算 ÷ (1 + {fee:g}%) 计算，金额四舍五入到分。"
            "未另计滑点、最低佣金、退出费用、现金收益和额外分红。"
        ),
        (
            "总资产 = 现金 + 份额 × 期末价。投入收益率 = (期末总资产 − 累计入金) ÷ 累计入金。"
            "组合净值从 1 开始，逐日乘以 日末总资产 ÷ (前日末资产 + 当日开盘前入金)，"
            "最大回撤取该净值相对历史峰值的最大跌幅。"
        ),
        (
            "XIRR 用外部入金和期末总资产按实际天数、365 天年化。多次变号时保留为空。"
            "平均仓位为各样本日收盘后持仓市值占总资产比例的算术平均。"
        ),
    ]
    warnings = ["区间教学模拟，非实盘账单。只比较所选样本，不据此推断长期胜率。"]
    if mode == "nav":
        rules.append("场外净值模型按预先提交的金额和受理日未知单位净值申购，份额按两位小数四舍五入。")
        warnings.append(
            "明确不可申购的记录只做估值。其他净值日假设可受理，未覆盖产品特定确认时差、"
            "巨额赎回、分红与暂停申购公告，实际请核对基金合同。"
        )
    elif mode == "raw":
        rules.append(
            f"原始行情按开盘价和每笔 {params['lot']} 份的整数倍模拟买入。"
            "甲上月余款并入下月计划，乙余款计入可用预留金。"
        )
        warnings.append("原始价格未重建除息、折算及分红，开盘价不保证真实成交。")
    else:
        rules.append("按开盘价买入，收盘价估值，允许碎份额。")
        warnings.append("复权或归一化价格教学模型。允许碎份额，不能还原当时交易单位或真实成交。")
    if not all(b.known for b in rows):
        warnings.append("部分记录缺历史公布日。按所属日盘后可知作事后重建，无法证明当时已见。")
    if len(rows) <= window:
        warnings.append(f"样本仅 {len(rows)} 条，尚无完整 {window} 期前高可供触发。")
    if (date.fromisoformat(rows[-1].date) - date.fromisoformat(rows[0].date)).days < 365:
        warnings.append("区间不足一年，XIRR 年化可能放大短期波动，请先看期末金额与实际盈亏。")
    if fixed["pending"] or timing["pending"]:
        warnings.append("尚有待成交计划，期末未按最后一根线强行成交。")
    for info in [fixed, timing]:
        if info["xirr_note"] and info["xirr_note"] not in warnings:
            warnings.append(info["xirr_note"])
    return rules, warnings


def compare(
    bars,
    start=None,
    end=None,
    *,
    budget=1000,
    threshold=8,
    window=20,
    reserve=30,
    fee=0.05,
    mode="auto",
    lot=100,
):
    """Compare same-date, same-cash plans. Rates are expressed as percentage points.

    The optional available_date is the first calendar day whose close makes a
    record known. If absent, the result is labelled an ex-post reconstruction.
    """
    cash = number(budget, "每月预算", minimum=CENT, maximum=D("100000000"))
    if cash != money(cash):
        raise ValueError("每月预算最多两位小数")
    hurdle = number(threshold, "回撤阈值（%）", minimum=D("0.0001"), maximum=D("100"))
    fraction = number(reserve, "预留比例（%）", maximum=D("100"))
    rate = number(fee, "费率（%）", maximum=D("100")) / 100
    for value, label in ((rate * 100, "费率"), (hurdle, "回撤阈值"), (fraction, "预留比例")):
        if value != round(value, 6):
            raise ValueError(f"{label}最多六位小数")
    window = integer(window, "前高窗口", 1, 5000)
    lot = integer(lot, "最小交易单位", 1, 1000000)
    rows, mode = sessions(bars, start, end, mode)
    params = {
        "budget": float(cash),
        "threshold": float(hurdle),
        "window": window,
        "reserve": float(fraction),
        "fee": percent(rate),
        "mode": mode,
        "lot": lot,
    }
    fixed = Account("fixed", "固定定投", mode, lot, rate)
    timing = Account("timing", "回撤加仓", mode, lot, rate)
    monthly = money(cash * (ONE - fraction / 100))
    invested = ZERO
    peaks = deque()
    seen = 0
    armed = True
    curve, flows, signals = [], [], []
    # Release events may fall outside a session, e.g. a NAV announced on Saturday.
    calendar = {r.date: r for r in rows}
    released = defaultdict(list)
    for row in rows:
        released[row.available].append(row)
    month = None
    for d in sorted(calendar.keys() | released.keys()):
        bar = calendar.get(d)
        if bar:
            inflow = ZERO
            if month != d[:7]:
                month = d[:7]
                invested += cash
                inflow = cash
                flows.append((d, -cash))
                for account in (fixed, timing):
                    account.deposit(d, cash)
                fixed.place(d, fixed.free_cash, "monthly", "每月按计划投入可用现金", d)
                if monthly:
                    timing.place(
                        d,
                        monthly if fraction else timing.free_cash,
                        "monthly",
                        f"本月先投入 {100 - float(fraction):g}%",
                        d,
                    )
            for account in (fixed, timing):
                account.execute(bar)
                account.mark(bar, inflow)
            curve.append(
                {
                    "date": d,
                    "close": float(bar.close),
                    "deposit": amount(inflow),
                    "invested": amount(invested),
                    "fixed": amount(fixed.previous),
                    "timing": amount(timing.previous),
                    "fixed_nav": round(float(fixed.nav), 10),
                    "timing_nav": round(float(timing.nav), 10),
                    "fixed_cash": amount(fixed.cash),
                    "timing_cash": amount(timing.cash),
                    "gap": float(money(timing.previous) - money(fixed.previous)),
                }
            )
        for observed in released.get(d, ()):
            # A monotone queue keeps the first occurrence of tied highs and
            # expires each observation after exactly 'window' later comparisons.
            while peaks and peaks[0][0] < seen - window:
                peaks.popleft()
            if seen >= window and observed.signal_allowed:
                peak = peaks[0][1]
                dd = (peak.close - observed.close) * 100 / peak.close
                if armed and dd >= hurdle and fraction:
                    reason = (
                        f"{observed.date} 较前 {window} 期最高收盘或净值"
                        f"（{peak.date}，{peak.close:f}）回落 {dd:.2f}%，达到 {hurdle.normalize():f}%"
                    )
                    available = timing.free_cash
                    timing.place(d, available, "drop", reason, observed.date)
                    signals.append(
                        {
                            "date": d,
                            "observation_date": observed.date,
                            "peak_date": peak.date,
                            "peak": float(peak.close),
                            "close": float(observed.close),
                            "drawdown_pct": round(float(dd), 6),
                            "budget": amount(available),
                        }
                    )
                    armed = False
                elif not armed and dd <= hurdle / 2:
                    armed = True
            while peaks and peaks[-1][1].close < observed.close:
                peaks.pop()
            peaks.append((seen, observed))
            seen += 1
    actual_end = rows[-1].date
    a, b = (acct.snapshot(flows, invested, actual_end, len(rows)) for acct in (fixed, timing))
    delta = curve[-1]["gap"]
    worst, summary = _explain(a, b, curve, delta)
    rules, warnings = _notes(rows, mode, params, a, b)
    return {
        "version": VERSION,
        "start": rows[0].date,
        "end": actual_end,
        "requested_start": start,
        "requested_end": end,
        "last_available": rows[-1].available,
        "params": params,
        "days": len(rows),
        "invested": amount(invested),
        "fixed": a,
        "timing": b,
        "curve": curve,
        "signals": signals,
        "delta": delta,
        "summary": summary,
        "worst_gap": worst,
        "rules": rules,
        "warnings": warnings,
    }


def budget_check():
    """Independent fixed-value example. This does not use a drawdown trigger."""
    accounts = [
        Account("fixed", "全额买入", "adjusted", 1, ZERO),
        Account("target", "补到目标市值", "adjusted", 1, ZERO),
    ]
    flows = []
    invested = ZERO
    for d, price in [("2025-01-02", D("1.00")), ("2025-01-27", D("1.10")), ("2025-02-05", D("1.10"))]:
        session = Session(d, d, price, price, True, True)
        if d == "2025-01-27":
            # The gain has occurred before the second deposit. Use that
            # previously marked position to plan a top-up at the next session.
            for acct in accounts:
                acct.mark(session, ZERO)
            continue
        cash = D(1000)
        flows.append((d, -cash))
        invested += cash
        for acct in accounts:
            acct.deposit(d, cash)
            limit = cash if acct.key == "fixed" else min(cash, max(ZERO, invested - acct.market))
            if limit:
                acct.place(d, limit, "monthly", acct.name, d)
            acct.execute(session)
            acct.mark(session, cash)
    return {acct.key: acct.snapshot(flows, invested, d, 3) for acct in accounts}
